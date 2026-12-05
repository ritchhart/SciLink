"""``campaign.json`` — the source of truth, and the only writable one.

The campaign document is plain text on purpose. It is what a person opens when
an ingest agent mis-links a file, what ``git diff`` can show, and what an
editor on a synced folder can merge. The SQLite index beside it
(``index.py``) is built FROM this and is disposable; never the reverse.

    <campaign>/campaign.json        this
    <campaign>/campaign.sqlite      derived, rebuilt on demand
    <campaign>/campaign.json.lock   held for every change

One campaign per session, and a session writes only its own: a campaign opened
from elsewhere is ``read_only`` and every mutating call on it raises. Reads
take no lock — the document is replaced whole by an atomic rename, so a reader
sees it before or after a change, never half of one. Writes take the lock from
``scilink.utils.file_lock`` (the pattern the instrument homes and the script
bank already use), so two agents in one campaign serialise instead of losing
each other's records.

Nothing here imports the server, chat or an orchestrator: a campaign outlives
any one session and must be readable without constructing an agent.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..utils.file_lock import path_lock
from . import ids, schema

CAMPAIGN_FILE = "campaign.json"

#: The ingest INBOX: a folder a person drops measured files into.
NOTEBOOK_DIR = "notebook"

#: The narrative a person WRITES — the lab notebook as prose, beside the
#: document rather than inside the inbox. The two are easy to confuse and are
#: deliberately different things: ``notebook/`` holds data waiting to be
#: ingested, ``notebook.md`` holds what the person has to say about it. A
#: narrative file that arrives in the inbox is classified as one by ingest and
#: recorded in ``notebook_paths``; this is the one the UI's editor writes.
NOTEBOOK_FILE = "notebook.md"

OUTPUTS_DIR = "outputs"

#: Refused above this size. A notebook is prose a person types; a multi-
#: megabyte one is a file that landed here by mistake, and the editor must not
#: try to load it into a browser.
MAX_NOTEBOOK_BYTES = 2 * 1024 * 1024


class CampaignError(RuntimeError):
    """The campaign cannot do what was asked."""


class ReadOnlyCampaign(CampaignError):
    """A write was attempted on a campaign this session does not own."""


def campaign_path(root: Any) -> Path:
    """Where the document lives for a campaign rooted at ``root``."""
    return Path(root).expanduser().resolve() / CAMPAIGN_FILE


def exists(root: Any) -> bool:
    return campaign_path(root).is_file()


def init(root: Any, campaign_id: str, title: str = "", objective: str = "") -> "Campaign":
    """Create a campaign at ``root``. Refuses to overwrite an existing one."""
    if not ids.is_campaign_id(campaign_id):
        raise CampaignError(
            f"'{campaign_id}' is not usable as a campaign id: 3-64 characters, "
            "letters, digits, underscore and dash, no spaces. A campaign id is "
            "meant to be transcribable, e.g. CdSeNPs_ElectrodeFabrication_122526.")
    root = Path(root).expanduser().resolve()
    path = campaign_path(root)
    if path.exists():
        raise CampaignError(f"A campaign already exists at {path}.")
    root.mkdir(parents=True, exist_ok=True)
    doc = schema.empty_campaign(campaign_id, title=title, objective=objective)
    doc["created"] = _now()
    (root / NOTEBOOK_DIR).mkdir(exist_ok=True)
    (root / OUTPUTS_DIR).mkdir(exist_ok=True)
    _write_atomic(path, doc)
    return Campaign(root)


def ensure_campaign(root: Any, *, campaign_id: str = "", title: str = "",
                    objective: str = "") -> Optional["Campaign"]:
    """Make ``root`` a campaign if it is not one already. Never raises.

    This is what a session calls as it is created, and it is why the
    surfaces may say "campaign" at all: a session directory with no
    ``campaign.json`` would make a Campaign tab a promise about nothing.
    Idempotent, so a restored session calls it as safely as a new one.

    The id defaults to the directory's own name folded onto the id
    alphabet — a session folder is already dated and mode-stamped, which
    is a usable transcribable id. A person renames it with
    ``set_meta(title=...)``; the id itself stays as minted, because
    records elsewhere cite it.

    Returns the campaign, or None when one could not be created — a
    read-only folder, say. Creating a campaign is bookkeeping and must
    never be the reason a session fails to start.
    """
    try:
        root = Path(root).expanduser().resolve()
        if exists(root):
            return Campaign(root)
        return init(root, ids.as_campaign_id(campaign_id or root.name),
                    title=title, objective=objective)
    except Exception:                                   # noqa: BLE001
        return None


def open_campaign(root: Any, *, read_only: bool = False) -> "Campaign":
    """Open the campaign at ``root``.

    ``read_only=True`` is how a session reads a campaign it does not own:
    cross-campaign questions are supported, cross-campaign writes are not.
    """
    if not exists(root):
        raise CampaignError(f"No {CAMPAIGN_FILE} at {Path(root).expanduser().resolve()}.")
    return Campaign(root, read_only=read_only)


def find_campaign(start: Any, *, max_up: int = 4) -> Optional[Path]:
    """The campaign root at or above ``start``, or None.

    A session holds one campaign and its children work in sub-directories of
    it (``<session>/analysis/``, ``<session>/planning/``), so an agent asked
    where its campaign is has to look UP, not down. Bounded so a session
    outside a campaign does not walk to the filesystem root and adopt
    somebody else's.
    """
    here = Path(start).expanduser().resolve()
    if here.is_file():
        here = here.parent
    for _ in range(max_up + 1):
        if exists(here):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None


def discover(search_root: Any, *, max_depth: int = 2) -> List[Dict[str, Any]]:
    """Campaigns at or under ``search_root``, shallowest first.

    Bounded depth: a session root holds campaign directories, not a tree of
    them, and an unbounded walk over a synced folder is slow enough to notice.
    """
    base = Path(search_root).expanduser().resolve()
    found: List[Dict[str, Any]] = []
    if not base.is_dir():
        return found
    for depth in range(max_depth + 1):
        for path in sorted(base.glob("/".join(["*"] * depth + [CAMPAIGN_FILE]))):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            found.append({"id": doc.get("id"), "title": doc.get("title"),
                          "status": doc.get("status"), "root": str(path.parent),
                          "counts": {k: len(doc.get(schema.TABLE[k]) or [])
                                     for k in schema.KINDS}})
    return found


class Campaign:
    """One campaign's records. Construct through ``init`` / ``open_campaign``."""

    def __init__(self, root: Any, *, read_only: bool = False):
        self.root = Path(root).expanduser().resolve()
        self.path = campaign_path(self.root)
        self.read_only = bool(read_only)

    # ── reading ───────────────────────────────────────────────────────────

    def document(self) -> Dict[str, Any]:
        """The whole document. Prefer ``records`` / ``get`` in agent paths —
        this is the shape a person or the index reads, not a prompt."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CampaignError(f"Cannot read {self.path}: {exc}") from exc
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CampaignError(
                f"{self.path} is not valid JSON ({exc}). It is meant to be "
                "hand-editable, so this is usually a half-finished edit; the "
                f"last good copy is {self.path}.bak if a write made it.") from exc
        for kind in schema.KINDS:
            doc.setdefault(schema.TABLE[kind], [])
        return doc

    @property
    def id(self) -> str:
        return self.document().get("id") or ""

    def records(self, kind: str) -> List[Dict[str, Any]]:
        if kind not in schema.KINDS:
            raise CampaignError(f"'{kind}' is not a campaign record kind "
                                f"({', '.join(schema.KINDS)}).")
        return list(self.document().get(schema.TABLE[kind]) or [])

    def get(self, record_id: str, kind: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """One record by id, folding a hand-typed id onto the alphabet."""
        wanted = ids.canonical(record_id)
        doc = self.document()
        for k in ([kind] if kind else schema.KINDS):
            for rec in doc.get(schema.TABLE[k]) or []:
                if rec.get("id") == wanted:
                    return dict(rec, _kind=k)
        return None

    def ids_by_kind(self) -> Dict[str, set]:
        doc = self.document()
        return {k: {r.get("id") for r in (doc.get(schema.TABLE[k]) or []) if r.get("id")}
                for k in schema.KINDS}

    def counts(self) -> Dict[str, int]:
        doc = self.document()
        return {k: len(doc.get(schema.TABLE[k]) or []) for k in schema.KINDS}

    # ── writing ───────────────────────────────────────────────────────────

    def add(self, kind: str, record: Dict[str, Any]) -> str:
        """Add one record, minting its id when it has none. Returns the id."""
        return self.add_many(kind, [record])[0]

    def add_many(self, kind: str, records: Iterable[Dict[str, Any]]) -> List[str]:
        """Add several records in one locked write.

        One lock, one validation pass and one rename for a whole ingest: a
        plate's 24 samples should not be 24 rewrites of the document, and
        either all of them land or none do.
        """
        self._refuse_if_read_only("add to")
        if kind not in schema.KINDS:
            raise CampaignError(f"'{kind}' is not a campaign record kind "
                                f"({', '.join(schema.KINDS)}).")
        incoming = [dict(r) for r in records]
        if not incoming:
            return []
        with path_lock(self.path, label=f"campaign {self.root.name}"):
            doc = self.document()
            known = {k: {r.get("id") for r in (doc.get(schema.TABLE[k]) or [])}
                     for k in schema.KINDS}
            minted: List[str] = []
            problems: List[str] = []
            style = doc.get("id_style") or ids.STYLE_RANDOM
            for record in incoming:
                record.setdefault("created", _now())
                if not record.get("id"):
                    taken = set().union(*known.values()) if known else set()
                    # The kind letter and the label shape the id; uniqueness
                    # is still checked against every id in the campaign, so
                    # a crowded label space costs draws, never correctness.
                    record["id"] = ids.mint(
                        taken | set(minted), kind=kind, style=style,
                        label=str(record.get("label") or record.get("title")
                                  or Path(str(record.get("path") or "")).stem))
                if kind in schema.DEFAULT_STATUS:
                    record.setdefault("status", schema.DEFAULT_STATUS[kind])
                # A record may reference one added in the same call.
                visible = {k: set(v) for k, v in known.items()}
                visible[kind] |= set(minted)
                problems.extend(schema.validate(kind, record, visible))
                minted.append(record["id"])
            if problems:
                raise schema.SchemaError("; ".join(problems))
            doc[schema.TABLE[kind]] = list(doc.get(schema.TABLE[kind]) or []) + incoming
            self._save(doc)
        return minted

    def update(self, record_id: str, changes: Dict[str, Any],
               kind: Optional[str] = None) -> Dict[str, Any]:
        """Merge ``changes`` into one record. Returns the record as stored.

        ``None`` as a value removes the field, which is how a review is
        cleared (``needs_review: None``) rather than left as ``false``.
        """
        self._refuse_if_read_only("update")
        wanted = ids.canonical(record_id)
        with path_lock(self.path, label=f"campaign {self.root.name}"):
            doc = self.document()
            for k in ([kind] if kind else schema.KINDS):
                rows = doc.get(schema.TABLE[k]) or []
                for i, rec in enumerate(rows):
                    if rec.get("id") != wanted:
                        continue
                    merged = {**rec, **changes}
                    # ``get`` tags a record with ``_kind`` for the caller's
                    # convenience; passing that record straight back in is the
                    # obvious thing to do, so strip the tag rather than
                    # failing validation on a field nobody set.
                    merged = {f: v for f, v in merged.items()
                              if v is not None and not f.startswith("_")}
                    merged["id"] = wanted
                    known = {kk: {r.get("id") for r in (doc.get(schema.TABLE[kk]) or [])}
                             for kk in schema.KINDS}
                    problems = schema.validate(k, merged, known)
                    if problems:
                        raise schema.SchemaError("; ".join(problems))
                    rows[i] = merged
                    doc[schema.TABLE[k]] = rows
                    self._save(doc)
                    return dict(merged, _kind=k)
        raise CampaignError(f"No record '{record_id}' in this campaign.")

    def link(self, record_id: str, to_id: str, field: str) -> Dict[str, Any]:
        """Append ``to_id`` to a list-valued reference field, idempotently."""
        self._refuse_if_read_only("link in")
        if field not in schema.MULTI:
            raise CampaignError(f"'{field}' is not a list of ids "
                                f"({', '.join(sorted(schema.MULTI))}); use update().")
        current = self.get(record_id)
        if current is None:
            raise CampaignError(f"No record '{record_id}' in this campaign.")
        target = ids.canonical(to_id)
        have = list(current.get(field) or [])
        if target not in have:
            have.append(target)
        return self.update(current["id"], {field: have}, kind=current["_kind"])

    def set_meta(self, **changes: Any) -> Dict[str, Any]:
        """Change campaign-level fields (title, objective, status, ids, notebooks)."""
        self._refuse_if_read_only("update")
        allowed = {"title", "objective", "status", "id_style", "notebook_paths"}
        unknown = set(changes) - allowed
        if unknown:
            raise CampaignError(f"Campaign has no field(s) {', '.join(sorted(unknown))}; "
                                f"settable: {', '.join(sorted(allowed))}.")
        if "id_style" in changes and not ids.is_style(changes["id_style"]):
            raise CampaignError(
                f"'{changes['id_style']}' is not an id style "
                f"({', '.join(ids.STYLES)}). Records already minted keep "
                "their ids either way; this is for the next ones.")
        with path_lock(self.path, label=f"campaign {self.root.name}"):
            doc = self.document()
            doc.update(changes)
            self._save(doc)
            return doc

    # ── the written notebook ──────────────────────────────────────────────

    @property
    def notebook_path(self) -> Path:
        """Where the campaign's own narrative lives (it need not exist)."""
        return self.root / NOTEBOOK_FILE

    def read_notebook(self) -> Dict[str, Any]:
        """The narrative, as the editor's surfaces need it.

        Never raises for a missing file: a campaign with nothing written yet
        is the normal starting state, and the editor opens on empty text.
        """
        path = self.notebook_path
        out: Dict[str, Any] = {"path": str(path), "exists": path.is_file(),
                               "text": "", "bytes": 0, "updated": None,
                               "truncated": False}
        if not out["exists"]:
            return out
        try:
            stat = path.stat()
            out["bytes"] = stat.st_size
            out["updated"] = datetime.fromtimestamp(stat.st_mtime).isoformat(
                timespec="seconds")
            if stat.st_size > MAX_NOTEBOOK_BYTES:
                out["truncated"] = True
                with path.open("r", encoding="utf-8", errors="replace") as fh:
                    out["text"] = fh.read(MAX_NOTEBOOK_BYTES)
            else:
                out["text"] = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise CampaignError(f"Cannot read {path}: {exc}") from exc
        return out

    def write_notebook(self, text: str, *, append: bool = False) -> Dict[str, Any]:
        """Replace (or extend) the narrative. Returns it as ``read_notebook``.

        Written atomically through the same rename the document uses, so an
        editor that saves while something reads never shows half a file. A
        person's prose is not validated — the only refusal is on size, and
        ``append`` exists because adding today's entry should not require
        sending back everything written before it.
        """
        self._refuse_if_read_only("write the notebook of")
        body = text if isinstance(text, str) else str(text)
        path = self.notebook_path
        if append and path.is_file():
            try:
                existing = path.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                raise CampaignError(f"Cannot read {path}: {exc}") from exc
            body = existing + ("" if existing.endswith("\n") else "\n") + body
        if len(body.encode("utf-8")) > MAX_NOTEBOOK_BYTES:
            raise CampaignError(
                f"The notebook would be over {MAX_NOTEBOOK_BYTES // 1024} KB. "
                "It is meant to be prose a person writes; move bulk content "
                f"into a file under {NOTEBOOK_DIR}/ and let ingest record it.")
        with path_lock(path, label=f"notebook {self.root.name}"):
            _write_text_atomic(path, body)
        return self.read_notebook()

    # ── open questions ────────────────────────────────────────────────────

    def open_questions(self) -> Dict[str, List[Dict[str, Any]]]:
        """What is waiting on a person.

        Three kinds, each a query rather than a stored list — a todo table
        would drift out of agreement with the plan it came from:

        ``unplaced``      datafiles with no sample and no experiment
        ``needs_review``  records an agent placed but was not sure about
        ``planned``       batches and experiments with nothing run yet
        """
        doc = self.document()
        datafiles = doc.get(schema.TABLE[schema.DATAFILE]) or []
        # Only a file that SHOULD belong to a sample is an open question. A
        # script, a report or the campaign's own notebook legitimately has
        # none, and a tray that nags about them forever is a tray nobody
        # reads.
        unplaced = [r for r in datafiles
                    if (r.get("kind") or "raw") in schema.SAMPLE_BEARING_KINDS
                    and not r.get("sample_ids") and not r.get("experiment_id")]
        needs_review = [dict(r, _kind=k) for k in schema.KINDS
                        for r in (doc.get(schema.TABLE[k]) or []) if r.get("needs_review")]
        planned = [dict(r, _kind=k) for k in (schema.BATCH, schema.EXPERIMENT)
                   for r in (doc.get(schema.TABLE[k]) or [])
                   if (r.get("status") or schema.DEFAULT_STATUS[k]) == "planned"]
        return {"unplaced": unplaced, "needs_review": needs_review, "planned": planned}

    # ── internals ─────────────────────────────────────────────────────────

    def _refuse_if_read_only(self, verb: str) -> None:
        if self.read_only:
            raise ReadOnlyCampaign(
                f"This session cannot {verb} campaign '{self.root.name}': a session "
                "writes only its own campaign. Other campaigns are readable so "
                "their data can be queried, and that is all.")

    def _save(self, doc: Dict[str, Any]) -> None:
        """Replace the document whole. Caller holds the lock."""
        doc["updated"] = _now()
        if self.path.is_file():
            try:
                self.path.replace(self.path.with_suffix(".json.bak"))
            except OSError:
                pass            # a missing backup must never fail a write
        _write_atomic(self.path, doc)


def _write_text_atomic(path: Path, text: str) -> None:
    """Same rename as the document's, for a file that is prose not JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".notebook-", suffix=".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write_atomic(path: Path, doc: Dict[str, Any]) -> None:
    """Write via a temporary file in the same directory, then rename.

    The rename is what makes an unlocked read safe; a temp file elsewhere
    would make it a copy across filesystems and lose that.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".campaign-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2, ensure_ascii=False, default=str)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")
