"""What an agent run produced, placed by its own record rather than its path.

Ingest (``ingest.py``) reads the inbox a person fills. This module reads what
the AGENTS left: the run records an analysis orchestrator keeps
(``analysis_results`` in its ``checkpoint.json``), each one of which already
says what it consumed and what it wrote:

    data_path / sources   the inputs — an ingested file, or a prior run's
                          output directory
    products[]            {path, description, size_bytes} — what it wrote
    derived_from          the analysis_id of the run it continued
    status / verification whether it is worth showing at all
    script_path           the code that produced it

That record is the link a path cannot give. In the measured campaign 509 of
531 files have no sample inferable from their name or location — they are
`.csv`, `.png` and `.json` under ``analysis/results/derive_.../`` — but every
one of them is a product of a run whose inputs are plate exports ingest has
already split into samples. So the samples come down the lineage: resolve each
input to the record it already is, inherit its samples, and the output is
placed without guessing.

Three choices worth stating:

**A product is a result, not a datafile.** The schema reserves ``datafile``
for one sample's data and ``result`` for anything that reduces or aggregates
across that shape. A derivation over a plate is a reduction, so each product
becomes a ``result`` row carrying the run's ``analysis_id`` — which is also
what groups the several products of one run back together.

**A failed run is not adopted.** Fourteen of the measured campaign's 29 runs
failed; they wrote nothing anybody should read, and recording them as results
would fill the campaign with attempts. They are counted in the report so the
number is visible, not hidden.

**Inherited samples are capped.** A result over one plate carries its 96
samples, which is the join that makes "everything about this sample"
answerable. A result over twenty plates would carry a thousand ids on one row,
so past ``max_inherited_samples`` the link is left to ``derived_from`` — which
still reaches the samples one hop further out — and the row says why.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from . import schema
from .store import Campaign

logger = logging.getLogger(__name__)

#: ``result.kind`` by product suffix. Anything unrecognised is ``other``;
#: a wrong kind is cosmetic, an invented one would fail validation.
_KIND_BY_SUFFIX = {
    ".png": "figure", ".jpg": "figure", ".jpeg": "figure", ".svg": "figure",
    ".pdf": "figure", ".gif": "figure",
    ".csv": "table", ".tsv": "table", ".xlsx": "table", ".parquet": "table",
    ".md": "report", ".txt": "report", ".html": "report", ".rst": "report",
    ".json": "other", ".npy": "other", ".npz": "other", ".pkl": "model",
    ".pt": "model", ".pth": "model", ".onnx": "model",
}

#: Beyond this many samples behind one result, the sample link is dropped and
#: lineage is left to ``derived_from``. One plate's worth: a result over a
#: plate is worth joining directly, a result over the whole campaign is not.
MAX_INHERITED_SAMPLES = 96


def register_artifact(campaign: Campaign, path: Any, title: str = "", *,
                      kind: Optional[str] = None,
                      sample_ids: Optional[Sequence[str]] = None,
                      experiment_id: Optional[str] = None,
                      derived_from: Optional[Sequence[str]] = None,
                      analysis_id: Optional[str] = None,
                      script: Optional[str] = None) -> Optional[str]:
    """Register one finished artifact as a result. Returns its id, or None.

    The other way a result arrives: not a run's declared product but a file a
    tool just wrote and called a deliverable. Idempotent by path — recording
    the same file twice returns the id it already has, so a tool that
    rewrites its output does not multiply rows.

    Returns None rather than raising: this is bookkeeping beside a tool that
    has already done its work, and a campaign that refuses the row must not
    fail the tool. The refusal is logged.
    """
    rel = _relative(path, campaign.root)
    if not rel:
        return None
    try:
        for record in campaign.records(schema.RESULT):
            if record.get("path") == rel:
                return record["id"]
        return campaign.add(schema.RESULT, {
            "title": (title or Path(rel).stem.replace("_", " ").strip())[:500],
            "path": rel,
            "kind": kind if kind in schema.RESULT_KIND else _kind(rel),
            "sample_ids": list(sample_ids) if sample_ids else None,
            "experiment_id": experiment_id,
            "derived_from": list(derived_from) if derived_from else None,
            "analysis_id": analysis_id,
            "script": script,
            "source": "agent",
        })
    except Exception as exc:                            # noqa: BLE001
        logger.warning("Artifact %s not registered in campaign %s: %s",
                       rel, campaign.root.name, exc)
        return None


def from_checkpoint(path: Any) -> List[Dict[str, Any]]:
    """The run records in an orchestrator checkpoint, or an empty list.

    Reads the file rather than an orchestrator: a campaign must be buildable
    from a session that is not running, and a checkpoint is the durable copy
    of what the session knew.
    """
    try:
        doc = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    records = doc.get("analysis_results")
    return [r for r in records if isinstance(r, dict)] if isinstance(records, list) else []


def adopt(campaign: Campaign, records: Iterable[Dict[str, Any]], *,
          include_failed: bool = False,
          max_inherited_samples: int = MAX_INHERITED_SAMPLES) -> Dict[str, Any]:
    """Register each run's products as results, placed through the run record.

    Idempotent: a product already registered at the same path is skipped, so
    adopting after every run (or re-adopting a whole session) adds only what
    is new. Runs are taken in order, so a run that consumed an earlier run's
    output resolves against results this same call wrote.
    """
    runs = [r for r in records if isinstance(r, dict)]
    report: Dict[str, Any] = {
        "runs": len(runs), "adopted": 0, "results": 0, "skipped_existing": 0,
        "skipped_failed": 0, "unresolved_inputs": [], "no_products": [],
        # The rows this call wrote, in order — what a caller cites instead of
        # a list of paths.
        "ids": [],
    }
    if not runs:
        return report

    known = _existing(campaign)
    # analysis_id -> the result ids written for that run, so a later run's
    # `derived_from` and a source path inside its output directory both land.
    by_run: Dict[str, List[str]] = dict(known.by_run)
    by_outdir: Dict[str, List[str]] = dict(known.by_outdir)

    for run in runs:
        analysis_id = str(run.get("analysis_id") or "").strip()
        if not _succeeded(run) and not include_failed:
            report["skipped_failed"] += 1
            continue

        products = _products(run)
        if not products:
            report["no_products"].append(analysis_id)
            continue

        inputs, unresolved = _resolve_inputs(run, known, by_run, by_outdir)
        if unresolved:
            report["unresolved_inputs"].extend(unresolved)
        sample_ids, dropped = _inherit_samples(inputs, known, max_inherited_samples)
        experiment_id = _inherit_experiment(inputs, known)
        verdict = _verdict(run)
        script = _relative(_script_path(run), campaign.root)
        note = (f"{dropped} samples behind this result; the link is left to "
                f"derived_from") if dropped else None

        pending: List[Dict[str, Any]] = []
        for product in products:
            rel = _relative(product.get("path"), campaign.root)
            if not rel or rel in known.paths:
                report["skipped_existing"] += 1
                continue
            pending.append({
                "title": str(product.get("description")
                             or Path(rel).name)[:500],
                "path": rel,
                "kind": _kind(rel),
                "analysis_id": analysis_id or None,
                "derived_from": inputs or None,
                "sample_ids": sample_ids or None,
                "experiment_id": experiment_id,
                "verdict": verdict,
                "script": script,
                "source": "agent",
                "review_note": note,
            })
            known.paths.add(rel)

        if not pending:
            continue
        minted = campaign.add_many(schema.RESULT, pending)
        for record, rid in zip(pending, minted):
            # A run further down the chain inherits from these, so they are
            # visible to the rest of this call and not only on re-adoption.
            known.by_id[rid] = record
            known.by_path.setdefault(record["path"], record)
        if analysis_id:
            by_run.setdefault(analysis_id, []).extend(minted)
        outdir = _relative(run.get("output_directory"), campaign.root)
        if outdir:
            by_outdir.setdefault(outdir, []).extend(minted)
        report["adopted"] += 1
        report["results"] += len(minted)
        report["ids"].extend(minted)

    report["unresolved_inputs"] = sorted(set(report["unresolved_inputs"]))[:20]
    return report


def adopt_into_session(base_dir: Any, records: Iterable[Dict[str, Any]],
                       **kwargs: Any) -> Optional[Dict[str, Any]]:
    """Adopt a run's records into the campaign this session serves.

    Returns the report, or None when the session has no campaign — which is
    how a run in a plain session stays exactly as it was. Never raises: a run
    has already done its work when this is called, so a campaign that refuses
    the rows is a logged warning, not a failed analysis.

    This is the hook that makes adoption automatic. ``scilink campaign adopt``
    remains for a session that predates the campaign, or one whose rows were
    cleared.
    """
    try:
        from .store import find_campaign, open_campaign
        root = find_campaign(base_dir)
        if root is None:
            return None
        return adopt(open_campaign(root), records, **kwargs)
    except Exception as exc:                            # noqa: BLE001
        logger.warning("Run records not adopted into the campaign at %s: %s",
                       base_dir, exc)
        return None


# ── what the campaign already holds ───────────────────────────────────────

class _Known:
    """The campaign's current rows, indexed the way adoption asks for them."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.paths: set = set()
        self.by_path: Dict[str, Dict[str, Any]] = {}
        self.by_id: Dict[str, Dict[str, Any]] = {}
        self.by_run: Dict[str, List[str]] = {}
        self.by_outdir: Dict[str, List[str]] = {}


def _existing(campaign: Campaign) -> _Known:
    known = _Known(Path(campaign.root))
    for kind in (schema.DATAFILE, schema.RESULT):
        for record in campaign.records(kind):
            known.by_id[record["id"]] = record
            path = record.get("path")
            if path:
                known.paths.add(path)
                known.by_path.setdefault(path, record)
                if kind == schema.RESULT:
                    known.by_outdir.setdefault(
                        str(Path(path).parent), []).append(record["id"])
            if kind == schema.RESULT and record.get("analysis_id"):
                known.by_run.setdefault(record["analysis_id"], []).append(record["id"])
    return known


# ── reading one run ───────────────────────────────────────────────────────

def _succeeded(run: Dict[str, Any]) -> bool:
    """Did this run produce something worth recording?

    A record that does not SAY it succeeded is treated as one that did not:
    the orchestrator always writes a status, so a missing one means the
    record was assembled by something else and nothing here should assume.
    """
    if str(run.get("status") or "").lower() not in ("success", "ok", "completed"):
        return False
    return str(_verification(run).get("verdict") or "pass").lower() != "fail"


def _verification(run: Dict[str, Any]) -> Dict[str, Any]:
    full = run.get("full_result")
    verification = (full or {}).get("verification") if isinstance(full, dict) else None
    return verification if isinstance(verification, dict) else {}


def _verdict(run: Dict[str, Any]) -> Optional[str]:
    """What the run's own verifier said, verbatim. Nothing here judges."""
    verdict = _verification(run).get("verdict")
    return str(verdict) if verdict else None


def _script_path(run: Dict[str, Any]) -> Optional[str]:
    """The code the run ran. The orchestrator writes it inside
    ``full_result``; a caller assembling a record by hand puts it at the top
    level, so both are read."""
    full = run.get("full_result")
    nested = (full or {}).get("script_path") if isinstance(full, dict) else None
    path = nested or run.get("script_path")
    return str(path) if path else None


def _products(run: Dict[str, Any]) -> List[Dict[str, Any]]:
    full = run.get("full_result")
    products = (full or {}).get("products") if isinstance(full, dict) else None
    if not isinstance(products, list):
        return []
    return [p for p in products if isinstance(p, dict) and p.get("path")]


def _sources(run: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    sources = run.get("sources")
    if isinstance(sources, list):
        out.extend(str(s) for s in sources if s)
    elif isinstance(sources, str) and sources:
        out.append(sources)
    data_path = run.get("data_path")
    if isinstance(data_path, str) and data_path and data_path not in out:
        out.append(data_path)
    return out


def _resolve_inputs(run: Dict[str, Any], known: _Known,
                    by_run: Dict[str, List[str]],
                    by_outdir: Dict[str, List[str]]) -> tuple:
    """Record ids for what this run consumed, plus what could not be placed.

    Three ways in, strongest first: the explicit ``derived_from`` chain, a
    source that IS a registered datafile, and a source that points into a
    prior run's output directory (which the sibling results already cover).
    """
    resolved: List[str] = []
    unresolved: List[str] = []

    parent = run.get("derived_from")
    if isinstance(parent, str) and parent and parent != "None":
        resolved.extend(by_run.get(parent, ()))

    for source in _sources(run):
        rel = _relative(source, known.root)
        hit = known.by_path.get(rel)
        if hit:
            resolved.append(hit["id"])
            continue
        # A source that is a prior run's OUTPUT DIRECTORY (how a derivation
        # names what it continues), or one file inside it.
        siblings = by_outdir.get(rel) or by_outdir.get(str(Path(rel).parent))
        if siblings:
            resolved.extend(siblings)
            continue
        unresolved.append(rel)

    seen: Dict[str, None] = {}
    for rid in resolved:
        seen.setdefault(rid, None)
    return list(seen), unresolved


def _inherit_samples(inputs: Sequence[str], known: _Known,
                     cap: int) -> tuple:
    """The samples behind a run's inputs, or none when there are too many."""
    samples: Dict[str, None] = {}
    for rid in inputs:
        for sid in (known.by_id.get(rid) or {}).get("sample_ids") or ():
            samples.setdefault(sid, None)
    if len(samples) > cap:
        return [], len(samples)
    return list(samples), 0


def _inherit_experiment(inputs: Sequence[str], known: _Known) -> Optional[str]:
    """The inputs' experiment when they agree on one, else none.

    A run over two experiments belongs to neither, and picking the first
    would attribute it to half of what it read.
    """
    found: Dict[str, None] = {}
    for rid in inputs:
        experiment_id = (known.by_id.get(rid) or {}).get("experiment_id")
        if experiment_id:
            found.setdefault(experiment_id, None)
    return next(iter(found)) if len(found) == 1 else None


def _kind(path: str) -> str:
    return _KIND_BY_SUFFIX.get(Path(path).suffix.lower(), "other")


def _relative(path: Any, root: Any) -> Optional[str]:
    """``path`` relative to the campaign root, or absolute when it is outside.

    Paths in a run record are absolute and were written by whichever machine
    ran the session, so the campaign stores what it can make relative and
    leaves the rest alone rather than guessing at a prefix.
    """
    if not path:
        return None
    candidate = Path(str(path))
    try:
        return str(candidate.resolve().relative_to(Path(root).resolve()))
    except (ValueError, OSError):
        return str(candidate)
