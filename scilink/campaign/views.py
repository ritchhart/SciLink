"""What a surface shows: plain dicts, so the CLI and the web UI agree.

The campaign is a UI feature before it is a CLI feature — ``scilink ui`` is
the target, and ``scilink campaign`` is the headless view of the same thing.
So neither surface is allowed to compute what it shows. Every view here is a
pure function from a ``Campaign`` to a JSON-able dict; the CLI prints one and
the API (stage 6) returns one, the way ``server/memory_api.py`` already keeps
its endpoints thin.

Three consequences worth stating, because they are what makes this worth a
module rather than two bits of formatting:

**The status view is a state view, not a table browser.** The stated problem
is that progress gets lost, so ``status_view`` answers "where does this
campaign stand" — counts, what is waiting on a person, what was planned and
never run, what was produced most recently — and the schema browser
(``browse_view``) is the separate, secondary thing.

**Ordering and truncation are decided once.** A view takes a limit and
reports ``total`` beside the rows it returned, so a page of a thousand
samples does not depend on which surface asked.

**Labels come from the vocabulary.** A record kind's human name is
``scilink/ui/vocabulary.py``'s, exported to the frontend by
``scripts/gen_vocabulary.py`` — a view never invents a word a surface shows.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import ids, index, schema
from .store import NOTEBOOK_DIR, OUTPUTS_DIR, Campaign

#: Rows a list view returns unless asked otherwise.
PAGE = 50

#: Rows the status view's "recent" strip holds. A status view is read at a
#: glance; a longer list belongs in the browser.
RECENT = 8


def status_view(campaign: Campaign, *, recent: int = RECENT) -> Dict[str, Any]:
    """Where the campaign stands: the headline view of a session.

    Everything here is derived from the document — nothing is stored twice,
    so a hand-edit shows up on the next read.
    """
    doc = campaign.document()
    counts = {k: len(doc.get(schema.TABLE[k]) or []) for k in schema.KINDS}
    questions = campaign.open_questions()
    results = list(doc.get(schema.TABLE[schema.RESULT]) or [])
    return {
        "id": doc.get("id"),
        "title": doc.get("title") or doc.get("id"),
        "objective": doc.get("objective") or "",
        "status": doc.get("status") or "active",
        # Absent in a document written before the field existed, and that
        # reads correctly: random is what those ids were minted with.
        "id_style": doc.get("id_style") or ids.STYLE_RANDOM,
        "created": doc.get("created"),
        "updated": doc.get("updated"),
        "root": str(campaign.root),
        "read_only": campaign.read_only,
        "counts": counts,
        "progress": _progress(doc),
        "open_questions": {
            "unplaced": len(questions["unplaced"]),
            "needs_review": len(questions["needs_review"]),
            "planned": len(questions["planned"]),
            "total": sum(len(v) for v in questions.values()),
        },
        # The newest results, which is what "what has this campaign produced"
        # means at a glance. Results carry no timestamp of their own beyond
        # `created`, so that is the order.
        "recent_results": [_result_row(r) for r in
                           sorted(results, key=lambda r: str(r.get("created") or ""),
                                  reverse=True)[:max(0, recent)]],
        "notebook": _notebook_summary(campaign),
        "folders": _folders(campaign),
    }


def questions_view(campaign: Campaign, *, limit: int = PAGE) -> Dict[str, Any]:
    """What is waiting on a person, as three lists a surface can act on.

    Each row carries the id the write tools take, so a tray entry is
    actionable without a second lookup.
    """
    questions = campaign.open_questions()
    out: Dict[str, Any] = {}
    for key, rows in questions.items():
        out[key] = {
            "total": len(rows),
            "rows": [_question_row(key, r) for r in rows[:max(0, limit)]],
        }
    out["total"] = sum(len(rows) for rows in questions.values())
    return out


def browse_view(campaign: Campaign, kind: str, *, limit: int = PAGE,
                offset: int = 0) -> Dict[str, Any]:
    """One kind's rows, in document order, with its columns named.

    Document order is the order things happened, which is more useful than
    any sort a browser could pick by default.
    """
    if kind not in schema.KINDS:
        raise ValueError(f"'{kind}' is not a campaign record kind "
                         f"({', '.join(schema.KINDS)}).")
    rows = campaign.records(kind)
    start = max(0, int(offset))
    page = rows[start:start + max(0, int(limit))]
    return {
        "kind": kind,
        "table": schema.TABLE[kind],
        "columns": list(schema.known_fields(kind)),
        "display_columns": display_columns(kind),
        "total": len(rows),
        "offset": start,
        "rows": page,
    }


def display_columns(kind: str) -> List[str]:
    """The columns a list view shows for ``kind``, in order.

    Decided here rather than in a surface, because which columns APPLY is a
    schema fact: ``kind`` is declared on a datafile and a result only, and a
    browser that showed it for every kind left an empty column under
    batches and samples — which reads as missing data rather than as a
    field that does not exist. The classifying column is therefore
    ``status`` for the three kinds with a lifecycle and ``kind`` for the two
    with a type.
    """
    classifier = "status" if kind in schema.STATUS else "kind"
    return ["id", "name", "created", classifier, "links"]


def record_view(campaign: Campaign, record_id: str) -> Optional[Dict[str, Any]]:
    """One record with what is attached to it, which is why a surface opens one.

    A sample shows its batch and everything measured on it; a result shows
    what it came from. Returns None when the id names nothing.
    """
    record = campaign.get(record_id)
    if record is None:
        return None
    kind = record.get("_kind")
    out: Dict[str, Any] = {"kind": kind, "record": record, "related": {}}
    doc = campaign.document()

    if kind == schema.SAMPLE:
        batch_id = record.get("batch_id")
        out["related"]["batch"] = next(
            (b for b in doc.get(schema.TABLE[schema.BATCH]) or []
             if b.get("id") == batch_id), None) if batch_id else None
        out["related"]["experiments"] = [
            e for e in doc.get(schema.TABLE[schema.EXPERIMENT]) or []
            if record["id"] in (e.get("sample_ids") or ())]
        out["related"]["datafiles"] = [
            d for d in doc.get(schema.TABLE[schema.DATAFILE]) or []
            if record["id"] in (d.get("sample_ids") or ())]
        out["related"]["results"] = [
            _result_row(r) for r in doc.get(schema.TABLE[schema.RESULT]) or []
            if record["id"] in (r.get("sample_ids") or ())]
    elif kind == schema.BATCH:
        out["related"]["samples"] = [
            s for s in doc.get(schema.TABLE[schema.SAMPLE]) or []
            if s.get("batch_id") == record["id"]]
    elif kind == schema.EXPERIMENT:
        wanted = set(record.get("sample_ids") or ())
        out["related"]["samples"] = [
            s for s in doc.get(schema.TABLE[schema.SAMPLE]) or []
            if s.get("id") in wanted]
        out["related"]["datafiles"] = [
            d for d in doc.get(schema.TABLE[schema.DATAFILE]) or []
            if d.get("experiment_id") == record["id"]]
        out["related"]["results"] = [
            _result_row(r) for r in doc.get(schema.TABLE[schema.RESULT]) or []
            if r.get("experiment_id") == record["id"]]
    elif kind in (schema.DATAFILE, schema.RESULT):
        wanted = set(record.get("sample_ids") or ())
        out["related"]["samples"] = [
            s for s in doc.get(schema.TABLE[schema.SAMPLE]) or []
            if s.get("id") in wanted]
        out["related"]["derived_from"] = _rows_by_id(
            doc, record.get("derived_from") or ())
        # What was made FROM this one — the direction a person reads a result in.
        out["related"]["derives"] = [
            _result_row(r) for r in doc.get(schema.TABLE[schema.RESULT]) or []
            if record["id"] in (r.get("derived_from") or ())]
    return out


def file_view(campaign: Campaign, record_id: str, *,
              base: Any = None) -> Optional[Dict[str, Any]]:
    """The file a record names: whether it is there, and whether it is ours.

    A datafile row and most result rows carry a ``path``, which is the whole
    point of the campaign — a number a reviewer doubts leads back to the
    file behind it. A surface that shows a record should be able to show the
    file, so this reports the facts needed to do that and nothing more:

    ``exists`` / ``size`` / ``mtime``   the file as it is on disk now, since
        a record is an index entry and the file may have been moved since
    ``ext``                             the extension, lower-cased, no dot
    ``rel``                             the path relative to ``base``, when
        it is inside it — which is what a path-fenced file route takes
    ``served``                          whether a surface may fetch it

    **Facts, not a rendering decision.** There is no "this is an image"
    field: the surface that renders already classifies extensions (the web
    UI's preview dispatcher does), and a second classifier here would be
    the duplication this module exists to prevent.

    ``served`` is false for a file registered outside ``base``, which is a
    normal state and not an error: a campaign adopted from another session
    cites that session's files, and a hand-edited document can name
    anything at all. Nothing outside the area a surface is fenced on is
    offered for fetching, so an id a record happens to carry can never make
    an arbitrary file readable.
    """
    record = campaign.get(record_id)
    if record is None:
        return None
    text = str(record.get("path") or "")
    name = Path(text).name
    out: Dict[str, Any] = {
        "id": record.get("id"),
        "kind": record.get("_kind"),
        "title": record.get("title") or record.get("label") or name,
        "path": text,
        "name": name,
        "ext": Path(text).suffix.lower().lstrip("."),
        "exists": False,
        "size": 0,
        "mtime": None,
        "rel": None,
        "served": False,
        "reason": None,
    }
    if not text:
        out["reason"] = "no_path"
        return out
    path = Path(text).expanduser()
    # A relative path in a record is relative to the CAMPAIGN, not to
    # whatever directory the reader happens to be running in: `outputs/x.csv`
    # written by the CLI from the campaign root must resolve the same way for
    # a web server started somewhere else entirely.
    if not path.is_absolute():
        path = campaign.root / path
    try:
        resolved = path.resolve()
        if resolved.is_file():
            stat = resolved.stat()
            out["exists"] = True
            out["size"] = stat.st_size
            out["mtime"] = stat.st_mtime
    except OSError:
        pass                    # an unreadable path is simply not served
    if not out["exists"]:
        out["reason"] = "missing"
        return out
    if base:
        root = Path(str(base)).expanduser().resolve()
        if root == resolved or root in resolved.parents:
            out["rel"] = str(resolved.relative_to(root))
            out["served"] = True
    if not out["served"]:
        out["reason"] = "outside"
    return out


def notebook_view(campaign: Campaign) -> Dict[str, Any]:
    """The written narrative, plus the narrative files ingest found.

    Two different things under one word, which is exactly why they are
    returned together: ``notebook`` is what the editor writes,
    ``ingested`` is what arrived in the inbox.
    """
    out = campaign.read_notebook()
    doc = campaign.document()
    out["ingested"] = [
        {"path": d.get("path"), "kind": d.get("kind"), "id": d.get("id")}
        for d in doc.get(schema.TABLE[schema.DATAFILE]) or []
        if d.get("kind") == "report" and "notebook" in str(d.get("path") or "").lower()]
    out["declared"] = list(doc.get("notebook_paths") or [])
    out["read_only"] = campaign.read_only
    return out


def tables_view(campaign: Campaign) -> Dict[str, Any]:
    """The queryable tables and their columns, for a query box.

    Degrades rather than failing: a campaign whose index cannot be built is
    still browsable, so the view says so instead of raising at a surface.
    """
    try:
        return {"tables": index.tables(campaign), "available": True, "error": None}
    except Exception as exc:                            # noqa: BLE001
        return {"tables": {}, "available": False, "error": str(exc)}


# ── pieces ────────────────────────────────────────────────────────────────

def _progress(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Planned against done, per kind that has a status.

    This is the number the headline view exists for: a campaign with twelve
    planned experiments and two done is the state nobody should have to
    reconstruct from a folder.
    """
    out: Dict[str, Any] = {}
    for kind in (schema.BATCH, schema.SAMPLE, schema.EXPERIMENT):
        rows = doc.get(schema.TABLE[kind]) or []
        default = schema.DEFAULT_STATUS[kind]
        by_status: Dict[str, int] = {}
        for row in rows:
            by_status[row.get("status") or default] = (
                by_status.get(row.get("status") or default, 0) + 1)
        out[kind] = {"total": len(rows), "by_status": by_status}
    return out


def _result_row(record: Dict[str, Any]) -> Dict[str, Any]:
    """A result as a surface lists it: what it is, not every field it has."""
    return {
        "id": record.get("id"),
        "title": record.get("title"),
        "kind": record.get("kind") or "other",
        "path": record.get("path"),
        "verdict": record.get("verdict"),
        "analysis_id": record.get("analysis_id"),
        "n_samples": len(record.get("sample_ids") or ()),
        "n_sources": len(record.get("derived_from") or ()),
        "created": record.get("created"),
        # Figures are what a person wants rendered rather than listed.
        "is_figure": (record.get("kind") == "figure"),
    }


def _question_row(tray: str, record: Dict[str, Any]) -> Dict[str, Any]:
    """One tray entry: the id to act on, and enough to decide."""
    return {
        "id": record.get("id"),
        "kind": record.get("_kind") or (schema.DATAFILE if tray == "unplaced" else None),
        "label": (record.get("label") or record.get("title")
                  or record.get("path") or record.get("id")),
        "path": record.get("path"),
        "status": record.get("status"),
        "note": record.get("review_note") or record.get("hypothesis") or "",
        "plan_iteration": record.get("plan_iteration"),
    }


def _rows_by_id(doc: Dict[str, Any], ids: Iterable[str]) -> List[Dict[str, Any]]:
    """The rows a `derived_from` names, whichever table they are in."""
    wanted = set(ids)
    out: List[Dict[str, Any]] = []
    for kind in (schema.DATAFILE, schema.RESULT):
        for row in doc.get(schema.TABLE[kind]) or []:
            if row.get("id") in wanted:
                out.append(dict(row, _kind=kind))
    return out


def _notebook_summary(campaign: Campaign) -> Dict[str, Any]:
    try:
        notebook = campaign.read_notebook()
    except Exception:                                   # noqa: BLE001
        return {"exists": False, "bytes": 0, "updated": None, "lines": 0}
    return {"exists": notebook["exists"], "bytes": notebook["bytes"],
            "updated": notebook["updated"],
            "lines": notebook["text"].count("\n") + 1 if notebook["text"] else 0}


def _folders(campaign: Campaign) -> Dict[str, Any]:
    """The two folders a person puts things in and takes things from."""
    out: Dict[str, Any] = {}
    for key, name in (("inbox", NOTEBOOK_DIR), ("outputs", OUTPUTS_DIR)):
        path = campaign.root / name
        files = 0
        if path.is_dir():
            files = sum(1 for p in path.rglob("*")
                        if p.is_file() and not p.name.startswith("."))
        out[key] = {"name": name, "path": str(path), "exists": path.is_dir(),
                    "files": files}
    return out
