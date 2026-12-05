"""Getting files into the campaign: what this is, whose it is, and what to ask.

``notebook/`` is the inbox. A person drops what they took there and ingest
proposes where each file belongs. Three rules shape it, each learned from the
real campaign the proposal measures:

**Look inside the file; the path is the weak signal.** A reader
(``readers.py``) is asked first, and what it finds — a plate, 96 wells, a name
per well — is CONTENT evidence, strong enough to link on. A filename that
matches the lab's ``MMDDYY_Descriptor`` convention is NAME evidence, which
only ever *proposes*: it is written with ``needs_review`` so a person sees it.
Of 531 files in the measured campaign, 509 had no sample inferable from their
path, which is what a path-only ingest is worth.

**A large miss is one question, not a hundred.** Queueing five hundred
per-file questions loses the files as surely as dropping them. When the
unresolved share crosses ``ask_threshold`` the plan comes back ``blocked``
with ONE question about the pattern, and ``apply`` refuses it. A small miss
stays per-file, where a per-file question can actually be answered.

**An unknown format is a request for the instrument's file schema.** A suffix
no reader claims is reported once per format, with what a reader would need to
know (where the sample identity, the well or channel index and the acquisition
time live). That is the seam to the instrument-schema work outside this
project; a reader registered for the suffix turns every later file of that
format into content evidence.

Nothing here calls a model. The deterministic pass gathers evidence and states
what it cannot decide; an ``adjudicator`` callable is the seam where an agent
reads the unresolved items and proposes links (stage 3 wires one in). That
split is deliberate — the evidence is testable without a model, and the model
is handed a short list rather than a directory.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from . import readers, schema
from .store import NOTEBOOK_DIR, Campaign

# ── what a file is ────────────────────────────────────────────────────────

#: Not data: the campaign's own narrative, and code or notes beside it. The
#: narrative file matters most — 101426_Phosphate_Campaign_Notebook.txt parses
#: cleanly as MMDDYY_Descriptor and became a sample called "Phosphate", so
#: classification runs BEFORE any name parsing.
NARRATIVE = "narrative"
SCRIPT = "script"
NOTE = "note"
DATA = "data"

_SCRIPT_SUFFIXES = {".py", ".r", ".m", ".ipynb", ".sh", ".js", ".ts", ".sql"}
_NOTE_SUFFIXES = {".md", ".rst", ".docx", ".pdf"}
_NARRATIVE_RE = re.compile(r"(notebook|campaign_log|lab_?log|journal)", re.IGNORECASE)
_BACKUP_RE = re.compile(r"(backup|bak|copy|conditions|old|archive|template|"
                        r"draft|scratch|temp)", re.IGNORECASE)

#: MMDDYY_Descriptor, where the descriptor is EVERYTHING after the date.
#: Taking only the first token collapsed 102226_DyNO33_NaDBP into
#: 102226_DyNO33_NaH2PO4 — two different conditions, silently merged.
_NAME_RE = re.compile(r"^(?P<date>\d{6})[_-](?P<descriptor>.+)$")


def classify(path: Any) -> str:
    """``data`` / ``narrative`` / ``script`` / ``note`` for one file.

    Only ``data`` is a candidate for a sample. The five files the measured
    campaign's convention refused were all scripts or a backup, so this is
    the question a filename parser cannot answer and gets asked first.
    """
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in _SCRIPT_SUFFIXES:
        return SCRIPT
    if _NARRATIVE_RE.search(p.stem):
        return NARRATIVE
    if suffix in _NOTE_SUFFIXES:
        return NOTE
    if suffix in (".txt", "") and _BACKUP_RE.search(p.stem):
        return NOTE
    return DATA


def parse_name(stem: str) -> Optional[Dict[str, str]]:
    """``MMDDYY_Descriptor`` -> ``{date, descriptor}``, or None.

    The descriptor keeps every token after the date: the condition lives
    there, and two conditions are two experiments.
    """
    m = _NAME_RE.match(stem.strip())
    if not m:
        return None
    date, descriptor = m.group("date"), m.group("descriptor").strip("_- ")
    if not descriptor or not _plausible_date(date):
        return None
    return {"date": date, "descriptor": descriptor}


def _plausible_date(mmddyy: str) -> bool:
    try:
        month, day = int(mmddyy[:2]), int(mmddyy[2:4])
    except ValueError:
        return False
    return 1 <= month <= 12 and 1 <= day <= 31


# ── a plan ────────────────────────────────────────────────────────────────

CONTENT = "content"
NAME = "name"
NONE = "none"


@dataclass
class Proposal:
    """One file and where ingest thinks it belongs."""
    path: Path
    file_class: str
    evidence: str                       # content | name | none
    reason: str = ""
    datafile_kind: str = "raw"
    batch_label: Optional[str] = None
    sample_labels: List[str] = field(default_factory=list)
    experiment_title: Optional[str] = None
    performed_on: Optional[str] = None
    detail: Dict[str, Any] = field(default_factory=dict)

    @property
    def resolved(self) -> bool:
        return self.evidence != NONE

    @property
    def needs_review(self) -> bool:
        """Name evidence proposes; content evidence links."""
        return self.evidence == NAME


@dataclass
class SchemaRequest:
    """A format no reader claims. One per suffix, not one per file."""
    suffix: str
    count: int
    examples: List[str]

    @property
    def question(self) -> str:
        return (
            f"{self.count} file(s) with the '{self.suffix}' extension have no "
            f"reader, so nothing can be read out of them "
            f"(e.g. {', '.join(self.examples[:3])}). To ingest this format I "
            "need its file schema: where the sample identity lives, where the "
            "well or channel index lives, and where the acquisition time "
            "lives. With that a reader is registered once and every later "
            f"'{self.suffix}' file links on its contents instead of its name.")


@dataclass
class IngestPlan:
    """What ingest would do, before anything is written."""
    source: Path
    proposals: List[Proposal] = field(default_factory=list)
    schema_requests: List[SchemaRequest] = field(default_factory=list)
    blocked: bool = False
    block_question: str = ""
    applied: Dict[str, int] = field(default_factory=dict)

    @property
    def data(self) -> List[Proposal]:
        return [p for p in self.proposals if p.file_class == DATA]

    @property
    def resolved(self) -> List[Proposal]:
        return [p for p in self.data if p.resolved]

    @property
    def unresolved(self) -> List[Proposal]:
        return [p for p in self.data if not p.resolved]

    @property
    def narratives(self) -> List[Proposal]:
        return [p for p in self.proposals if p.file_class == NARRATIVE]

    def summary(self) -> Dict[str, Any]:
        by_evidence: Dict[str, int] = {}
        for p in self.data:
            by_evidence[p.evidence] = by_evidence.get(p.evidence, 0) + 1
        return {"files": len(self.proposals), "data": len(self.data),
                "by_evidence": by_evidence,
                "other": {c: sum(1 for p in self.proposals if p.file_class == c)
                          for c in (NARRATIVE, SCRIPT, NOTE)
                          if any(p.file_class == c for p in self.proposals)},
                "schema_requests": [r.suffix for r in self.schema_requests],
                "blocked": self.blocked}


Adjudicator = Callable[[IngestPlan], IngestPlan]


# ── scanning ──────────────────────────────────────────────────────────────

def scan(campaign: Campaign, source: Any = None, *,
         ask_threshold: float = 0.5, min_to_ask: int = 10,
         adjudicator: Optional[Adjudicator] = None) -> IngestPlan:
    """Look at every file under ``source`` and propose where it belongs.

    Writes nothing. ``source`` defaults to the campaign's ``notebook/``.

    ``ask_threshold`` / ``min_to_ask``: when at least ``min_to_ask`` data
    files are unresolved AND they are at least that share of the data files,
    the plan is blocked with one question instead of a queue of them.
    """
    root = Path(source) if source else campaign.root / NOTEBOOK_DIR
    plan = IngestPlan(source=root)
    if not root.is_dir():
        plan.block_question = f"No such directory to ingest: {root}"
        plan.blocked = True
        return plan

    unreadable: Dict[str, List[str]] = {}
    for path in sorted(p for p in root.rglob("*") if _ingestable(p)):
        plan.proposals.append(_propose(path, unreadable))

    plan.schema_requests = [
        SchemaRequest(suffix=suffix, count=len(names), examples=names)
        for suffix, names in sorted(unreadable.items())]

    if adjudicator is not None:
        plan = adjudicator(plan)

    _apply_ask_rule(plan, ask_threshold=ask_threshold, min_to_ask=min_to_ask)
    return plan


def _ingestable(path: Path) -> bool:
    if not path.is_file() or path.name.startswith("."):
        return False
    return not any(part.startswith(("_", ".")) for part in path.parts)


def _propose(path: Path, unreadable: Dict[str, List[str]]) -> Proposal:
    file_class = classify(path)
    if file_class != DATA:
        return Proposal(path=path, file_class=file_class, evidence=NONE,
                        reason=f"classified as {file_class}, not a sample's data",
                        datafile_kind="script" if file_class == SCRIPT else "report")

    manifest = readers.probe(path)
    named = parse_name(path.stem)

    if manifest:
        loaded = [e for e in manifest.entries if not e.detail.get("empty")]
        # Which of the two identifies a sample depends on whether the
        # instrument named it or merely numbered it: SkanIt writes Un0001,
        # Un0002 for every unknown, so two wells would collapse into one
        # sample on the name while the WELL is what tells them apart. A name
        # a person actually chose wins over the position.
        defaults = bool(manifest.detail.get("labels_are_instrument_defaults"))
        labels = [(e.position or e.label) if defaults else (e.label or e.position)
                  for e in (loaded or manifest.entries)]
        # The batch is THIS run's samples, and the container name an
        # instrument writes rarely identifies it: all 21 exports of the
        # measured campaign call their plate "Plate 1", so trusting it would
        # merge twenty plates into one batch. The run — the file's own
        # date and descriptor — is what distinguishes them, and the
        # container is kept as a description.
        batch_label = (f"{named['date']}_{named['descriptor']}" if named
                       else (f"{path.stem} ({manifest.container})"
                             if manifest.container else path.stem))
        detail = dict(manifest.detail, reader=manifest.reader)
        if manifest.container:
            detail["container"] = manifest.container
        return Proposal(
            path=path, file_class=DATA, evidence=CONTENT,
            reason=(f"{manifest.reader} read {len(loaded) or len(manifest.entries)} "
                    f"entr{'y' if len(labels) == 1 else 'ies'}"
                    + (f" from '{manifest.container}'" if manifest.container else "")),
            batch_label=batch_label,
            sample_labels=labels,
            experiment_title=_title(named, path),
            performed_on=(named or {}).get("date"),
            detail=detail)

    if not readers.has_reader(path):
        unreadable.setdefault(path.suffix.lower() or "(no extension)",
                              []).append(path.name)

    if named:
        return Proposal(
            path=path, file_class=DATA, evidence=NAME,
            reason=("the filename matches the MMDDYY_Descriptor convention; "
                    "nothing could be read from inside the file"),
            batch_label=f"{named['date']}_{named['descriptor']}",
            sample_labels=[path.stem],
            experiment_title=_title(named, path),
            performed_on=named["date"])

    return Proposal(path=path, file_class=DATA, evidence=NONE,
                    reason=("no reader could open it and the filename does not "
                            "match the MMDDYY_Descriptor convention"))


def _title(named: Optional[Dict[str, str]], path: Path) -> str:
    if named:
        return f"{named['descriptor']} ({named['date']})"
    return path.stem


def _apply_ask_rule(plan: IngestPlan, *, ask_threshold: float, min_to_ask: int) -> None:
    data, unresolved = plan.data, plan.unresolved
    if not data or len(unresolved) < min_to_ask:
        return
    share = len(unresolved) / len(data)
    if share < ask_threshold:
        return
    plan.blocked = True
    dirs = sorted({str(p.path.parent.relative_to(plan.source))
                   if p.path.parent != plan.source else "."
                   for p in unresolved})
    suffixes = sorted({p.path.suffix.lower() or "(none)" for p in unresolved})
    plan.block_question = (
        f"{len(unresolved)} of {len(data)} data files ({share:.0%}) have no "
        f"sample I can find. They are {', '.join(suffixes[:6])} files under "
        f"{', '.join(dirs[:5])}. Nothing has been written. Rather than asking "
        f"about each one: are these outputs of runs that should link through "
        f"their run record instead of their path, is a reader missing for one "
        f"of these formats, or should they be ingested unlinked?")


# ── applying ──────────────────────────────────────────────────────────────

def apply(campaign: Campaign, plan: IngestPlan, *,
          include_unresolved: bool = True) -> Dict[str, int]:
    """Write a plan's records. Refuses a blocked plan.

    Records are reused, not duplicated: a batch, sample or experiment the
    campaign already has under the same label is linked to rather than minted
    again, and a datafile already registered at the same path is skipped. So
    running ingest twice over an inbox is a no-op, which is what a watched
    directory needs.
    """
    if plan.blocked:
        raise IngestBlocked(plan.block_question)

    written = {k: 0 for k in schema.KINDS}
    written["skipped"] = 0

    known_paths = {r.get("path") for r in campaign.records(schema.DATAFILE)}
    batches = _by_label(campaign, schema.BATCH)
    experiments = _by_label(campaign, schema.EXPERIMENT, key="title")
    # Keyed by (batch, label): well A1 of two plates is two samples.
    samples = {_sample_key(r.get("batch_id"), r["label"]): r["id"]
               for r in campaign.records(schema.SAMPLE) if r.get("label")}

    for proposal in plan.proposals:
        rel = _relative(proposal.path, campaign.root)
        if rel in known_paths:
            written["skipped"] += 1
            continue
        if not proposal.resolved and not include_unresolved:
            continue

        batch_id = None
        if proposal.batch_label:
            batch_id = batches.get(proposal.batch_label)
            if batch_id is None:
                batch_id = campaign.add(schema.BATCH, {
                    "label": proposal.batch_label, "status": "prepared",
                    "source": "ingest", "needs_review": proposal.needs_review or None,
                    "description": {k: v for k, v in proposal.detail.items()
                                    if k in ("reader", "container", "wells",
                                             "loaded", "empty")} or None})
                batches[proposal.batch_label] = batch_id
                written[schema.BATCH] += 1

        # A 96-well plate is ONE locked write, not 96: the document is
        # replaced whole each time, so per-sample writes would rewrite a
        # growing file once per well.
        fresh = [label for label in proposal.sample_labels
                 if _sample_key(batch_id, label) not in samples]
        if fresh:
            minted = campaign.add_many(schema.SAMPLE, [
                {"label": label, "batch_id": batch_id, "status": "prepared",
                 "source": "ingest", "needs_review": proposal.needs_review or None}
                for label in fresh])
            for label, sid in zip(fresh, minted):
                samples[_sample_key(batch_id, label)] = sid
            written[schema.SAMPLE] += len(minted)
        sample_ids = [samples[_sample_key(batch_id, label)]
                      for label in proposal.sample_labels]

        experiment_id = None
        if proposal.experiment_title:
            experiment_id = experiments.get(proposal.experiment_title)
            if experiment_id is None:
                experiment_id = campaign.add(schema.EXPERIMENT, {
                    "title": proposal.experiment_title, "status": "done",
                    "source": "ingest", "performed_on": proposal.performed_on,
                    "sample_ids": sample_ids or None,
                    "needs_review": proposal.needs_review or None})
                experiments[proposal.experiment_title] = experiment_id
                written[schema.EXPERIMENT] += 1
            else:
                for sid in sample_ids:
                    campaign.link(experiment_id, sid, "sample_ids")

        # A script or the campaign notebook is settled by its classification,
        # not pending: only a file that should have a sample and has none is
        # a question for a person.
        pending = (proposal.file_class == DATA
                   and (proposal.needs_review or not proposal.resolved))
        campaign.add(schema.DATAFILE, {
            "path": rel, "kind": proposal.datafile_kind,
            "sample_ids": sample_ids or None, "experiment_id": experiment_id,
            "mtime": _mtime(proposal.path), "sha256": _sha256(proposal.path),
            "source": "ingest", "needs_review": pending or None,
            "review_note": proposal.reason if pending else None})
        written[schema.DATAFILE] += 1
        known_paths.add(rel)

    plan.applied = written
    return written


class IngestBlocked(RuntimeError):
    """The plan asked a question instead of guessing; answer it first."""


def _by_label(campaign: Campaign, kind: str, key: str = "label") -> Dict[str, str]:
    out: Dict[str, str] = {}
    for record in campaign.records(kind):
        label = record.get(key)
        if not label:
            continue
        out[label] = record["id"]
    return out


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root))
    except ValueError:
        return str(path.resolve())


def _mtime(path: Path) -> Optional[float]:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _sha256(path: Path, limit: int = 64 * 1024 * 1024) -> Optional[str]:
    """Content hash, so the same file arriving twice is recognised.

    Skipped above ``limit`` — a multi-gigabyte datacube should not be read
    twice just to notice it has not changed; path and mtime carry that.
    """
    try:
        if path.stat().st_size > limit:
            return None
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _sample_key(batch_id: Optional[str], label: str) -> str:
    """Samples are unique within a batch, not across the campaign."""
    return f"{batch_id or ''}/{label}"
