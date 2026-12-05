"""The campaign surface for the web UI — endpoints over ``campaign/views.py``.

Thin by construction. Every read here resolves the session's campaign and
calls one view function; the dict it returns is the response, unchanged.
``scilink campaign --json`` prints the same dicts, and a test holds the two
together, so there is no second answer for a surface to be wrong with.

What this module adds on top of the views is only what a surface needs and a
view cannot have:

- **Which campaign.** A session owns the campaign at or above its own
  directory (``find_campaign``), and a session made before the campaign layer
  has none — hence ``has_campaign`` on every payload rather than a 404, so
  the panel can offer to create one instead of looking broken.
- **Writes, through the store.** The trays are only useful if they can be
  acted on, so a person can place an unplaced file (``link``), correct a
  record an agent was unsure about (``revise``), write the notebook, and run
  the inbox through ingest. Every one of those goes through
  ``Campaign``'s validated, locked writes — never a file write from here.
- **One failure type.** ``CampaignApiError(status, message)`` so the
  endpoints stay as short as the memory panel's.

The notebook is the one asymmetry worth naming: it is writable HERE and
refused to agents (``campaign/guard.py``). This is the person's surface for
the person's file.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

#: Rows a browse or query returns when the caller names no limit.
PAGE = 50

#: The most a single request will return, whatever it asks for. A campaign
#: with 1,091 samples should not be able to put all of them in one response
#: because a query box said ``LIMIT 100000``.
MAX_PAGE = 500


class CampaignApiError(Exception):
    """A user-facing failure with an HTTP status."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ── resolving the session's campaign ──────────────────────────────────────

def _session_dir(session: Any) -> Path:
    """The session's own directory, from a WebSession or a path."""
    raw = getattr(session, "session_dir", None) or session
    return Path(str(raw)).expanduser().resolve()


def _campaign(session: Any, *, write: bool = False):
    """The session's campaign, or a CampaignApiError naming what to do.

    A session's campaign is the one at or ABOVE its directory, the same rule
    the agent tools and the CLI use: the session root holds it and the
    children work in sub-directories.
    """
    from scilink.campaign import find_campaign, open_campaign
    from scilink.campaign.store import CampaignError
    from scilink.ui.vocabulary import CAMPAIGN

    root = find_campaign(_session_dir(session))
    if root is None:
        raise CampaignApiError(404, CAMPAIGN["no_campaign"])
    try:
        campaign = open_campaign(root)
        # Read it HERE, so a half-finished hand edit is one 409 naming the
        # backup rather than a 500 from inside whichever view asked. The
        # document is hand-editable, so this is a normal state, not a bug.
        campaign.document()
        return campaign
    except CampaignError as exc:
        raise CampaignApiError(409, str(exc)) from exc


def _limit(value: Any, default: int = PAGE) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(n, MAX_PAGE))


def _offset(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


# ── reads ─────────────────────────────────────────────────────────────────

def snapshot(session: Any) -> Dict[str, Any]:
    """The panel's headline poll: where the campaign stands.

    The one endpoint that answers for a session with no campaign rather
    than failing — the panel renders an offer to create one.
    """
    from scilink.campaign import views

    try:
        campaign = _campaign(session)
    except CampaignApiError as exc:
        if exc.status != 404:
            raise
        return {"has_campaign": False, "message": exc.message,
                "session_dir": str(_session_dir(session))}
    view = views.status_view(campaign)
    view["has_campaign"] = True
    return view


def questions(session: Any, limit: Any = PAGE) -> Dict[str, Any]:
    """The three trays, each row carrying the id a write takes."""
    from scilink.campaign import views
    return views.questions_view(_campaign(session), limit=_limit(limit))


def browse(session: Any, kind: str, limit: Any = PAGE,
           offset: Any = 0) -> Dict[str, Any]:
    """One record kind's rows, paged, in document order."""
    from scilink.campaign import views
    try:
        return views.browse_view(_campaign(session), kind,
                                 limit=_limit(limit), offset=_offset(offset))
    except ValueError as exc:                           # not a record kind
        raise CampaignApiError(400, str(exc)) from exc


def record(session: Any, record_id: str) -> Dict[str, Any]:
    """One record and what is attached to it, both lineage directions."""
    from scilink.campaign import views
    view = views.record_view(_campaign(session), record_id)
    if view is None:
        raise CampaignApiError(404, f"No record '{record_id}' in this campaign.")
    return view


def record_file(session: Any, record_id: str) -> Dict[str, Any]:
    """The file a record names, as the preview pane needs it.

    Returns metadata only — the bytes come from the session's existing
    ``/files`` route via ``rel``, which is deliberate: that route is already
    path-fenced, already caches correctly for a figure rewritten in place,
    and already has a preview stack in front of it. Adding a second way to
    serve a file would be a second fence to get right.

    Keyed on a RECORD ID, never on a path the caller names. The only files
    reachable through this endpoint are the ones the document already
    registers, inside the session directory.
    """
    from scilink.campaign import views

    view = views.file_view(_campaign(session), record_id,
                           base=_session_dir(session))
    if view is None:
        raise CampaignApiError(404, f"No record '{record_id}' in this campaign.")
    return view


def notebook(session: Any) -> Dict[str, Any]:
    """The narrative the person writes, plus the notebook FILES ingest read."""
    from scilink.campaign import views
    return views.notebook_view(_campaign(session))


def tables(session: Any) -> Dict[str, Any]:
    """What the query box may refer to; says so when the index is off."""
    from scilink.campaign import views
    return views.tables_view(_campaign(session))


def query(session: Any, sql: str, limit: Any = PAGE) -> Dict[str, Any]:
    """One SELECT over the derived index.

    The refusal is the index's own (``index.QueryRefused``: SELECT only, no
    attach, no pragma) — this does not add a second policy, it reports the
    one there is.
    """
    from scilink.campaign import index

    campaign = _campaign(session)
    if not str(sql or "").strip():
        raise CampaignApiError(400, "Nothing to run.")
    try:
        rows = index.query(campaign, sql, limit=_limit(limit))
    except index.QueryRefused as exc:
        raise CampaignApiError(400, str(exc)) from exc
    except Exception as exc:                            # noqa: BLE001 - SQL error
        raise CampaignApiError(400, f"{type(exc).__name__}: {exc}") from exc
    return {"rows": rows, "count": len(rows),
            "columns": list(rows[0]) if rows else []}


# ── writes ────────────────────────────────────────────────────────────────

def write_notebook(session: Any, text: str, *, append: bool = False) -> Dict[str, Any]:
    """Save the narrative. The one campaign file this surface may write.

    ``append`` is how the panel adds today's entry without sending back
    everything written before it — which also means a stale editor tab
    cannot silently overwrite a day somebody else added.
    """
    from scilink.campaign.store import CampaignError

    campaign = _campaign(session, write=True)
    try:
        campaign.write_notebook("" if text is None else str(text), append=append)
    except CampaignError as exc:
        raise CampaignApiError(400, str(exc)) from exc
    return notebook(session)


def link(session: Any, record_id: str, to_id: str, field: str) -> Dict[str, Any]:
    """Place a record: append an id to a list-valued field.

    This is what makes the unplaced tray a tray rather than a list. The
    store validates that both ids exist and that the field takes a list.
    """
    from scilink.campaign import schema
    from scilink.campaign.store import CampaignError

    campaign = _campaign(session, write=True)
    if field not in schema.MULTI:
        raise CampaignApiError(
            400, f"'{field}' is not a list-valued field "
                 f"({', '.join(sorted(schema.MULTI))}).")
    try:
        updated = campaign.link(record_id, to_id, field)
    except (CampaignError, schema.SchemaError) as exc:
        raise CampaignApiError(400, str(exc)) from exc
    return {"record": updated, "questions": questions(session)}


def revise(session: Any, record_id: str, changes: Dict[str, Any]) -> Dict[str, Any]:
    """Correct a record — how a person clears the needs-review tray.

    A person looking at the row IS the review, so clearing the flag is
    allowed from here; leaving no way to say so would make the tray
    permanent. ``{"needs_review": null}`` removes the field, which is the
    store's own way of clearing it rather than storing a ``false``.
    """
    from scilink.campaign import schema
    from scilink.campaign.store import CampaignError

    campaign = _campaign(session, write=True)
    if not isinstance(changes, dict) or not changes:
        raise CampaignApiError(400, "No changes given.")
    try:
        updated = campaign.update(record_id, changes)
    except (CampaignError, schema.SchemaError) as exc:
        raise CampaignApiError(400, str(exc)) from exc
    return {"record": updated, "questions": questions(session)}


def set_meta(session: Any, changes: Dict[str, Any]) -> Dict[str, Any]:
    """The campaign's own title, objective, status and id style."""
    from scilink.campaign.store import CampaignError

    campaign = _campaign(session, write=True)
    allowed = {k: v for k, v in (changes or {}).items()
               if k in ("title", "objective", "status", "id_style")
               and v is not None}
    if not allowed:
        raise CampaignApiError(
            400, "Nothing to set: title, objective, status or id_style.")
    try:
        campaign.set_meta(**allowed)
    except CampaignError as exc:
        raise CampaignApiError(400, str(exc)) from exc
    return snapshot(session)


def create(session: Any, title: str = "", objective: str = "") -> Dict[str, Any]:
    """Make this session a campaign — for a session that predates the layer.

    New sessions are created as campaigns (``store.ensure_campaign``), so
    this is the retrofit path and nothing else. Idempotent.
    """
    from scilink.campaign import ensure_campaign

    campaign = ensure_campaign(_session_dir(session), title=title,
                               objective=objective)
    if campaign is None:
        raise CampaignApiError(
            500, "Could not create a campaign in this session directory.")
    return snapshot(session)


# ── the inbox ─────────────────────────────────────────────────────────────

def ingest_scan(session: Any, source: Optional[str] = None,
                ask_threshold: float = 0.5) -> Dict[str, Any]:
    """What ingest WOULD write for the files in the inbox. Writes nothing.

    Deterministic — the content readers, not a model — so this is safe to
    run from a button and show before anything is committed.
    """
    from scilink.campaign import ingest

    campaign = _campaign(session)
    root = _ingest_source(campaign, source)     # its own refusal, not wrapped
    try:
        plan = ingest.scan(campaign, root, ask_threshold=ask_threshold)
    except Exception as exc:                            # noqa: BLE001
        raise CampaignApiError(400, f"{type(exc).__name__}: {exc}") from exc
    return _plan_payload(plan)


def ingest_apply(session: Any, source: Optional[str] = None,
                 include_unresolved: bool = True,
                 ask_threshold: float = 0.5) -> Dict[str, Any]:
    """Write what ingest proposes, then answer with the new state.

    Re-scanned here rather than carried across two requests: a plan held in
    memory between a preview and an apply would be written against an inbox
    that may have changed, and ingest is idempotent anyway (a path already
    registered is skipped), so re-running is cheap and honest.
    """
    from scilink.campaign import ingest, schema

    campaign = _campaign(session, write=True)
    root = _ingest_source(campaign, source)     # its own refusal, not wrapped
    try:
        plan = ingest.scan(campaign, root, ask_threshold=ask_threshold)
        if plan.blocked:
            return {"written": None, "plan": _plan_payload(plan),
                    "snapshot": snapshot(session)}
        written = ingest.apply(campaign, plan,
                               include_unresolved=include_unresolved)
    except ingest.IngestBlocked as exc:
        raise CampaignApiError(409, str(exc)) from exc
    except Exception as exc:                            # noqa: BLE001
        raise CampaignApiError(400, f"{type(exc).__name__}: {exc}") from exc
    return {"written": {k: written.get(k, 0) for k in (*schema.KINDS, "skipped")},
            "plan": _plan_payload(plan), "snapshot": snapshot(session)}


def _ingest_source(campaign, source: Optional[str]) -> Optional[Path]:
    """A caller may name a folder, but only inside its own campaign.

    Without this the panel would be a directory reader for the whole
    machine; ingest's default (the campaign's ``notebook/``) is what the
    button actually uses.
    """
    if not source:
        return None
    root = campaign.root
    path = Path(str(source)).expanduser()
    if not path.is_absolute():
        path = root / path
    path = path.resolve()
    if root != path and root not in path.parents:
        raise CampaignApiError(
            400, "An ingest source has to be inside the campaign directory.")
    return path


def _plan_payload(plan) -> Dict[str, Any]:
    """An ingest plan as the panel shows it: the counts, then the files."""
    rows: List[Dict[str, Any]] = []
    for proposal in plan.proposals:
        rows.append({
            "name": Path(str(proposal.path)).name,
            "path": str(proposal.path),
            "file_class": getattr(proposal, "file_class", None),
            "kind": getattr(proposal, "kind", None),
            "evidence": proposal.evidence,
            "batch_label": proposal.batch_label,
            "n_samples": len(proposal.sample_labels or ()),
        })
    return {"source": str(plan.source), "summary": plan.summary(),
            "blocked": plan.blocked, "block_question": plan.block_question,
            "schema_requests": [r.question for r in plan.schema_requests],
            "files": rows}
