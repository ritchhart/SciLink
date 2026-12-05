"""How an agent reaches the campaign: five tools, and nothing else.

**No agent reads ``campaign.json``.** The document is a person's file — a
thousand samples of a real campaign are 180 KB, and pasting it into a prompt
is the context problem this layer exists to remove. An agent gets an
orientation (``campaign_overview``), a read-only query against the derived
index (``campaign_find``), and three narrow writes (``campaign_register``,
``campaign_link``, ``campaign_revise``). That is the whole surface.

Two consequences of the shape:

**A query answers a join, so the agent does not reconstruct one.** "Which
samples of the Nd batch have data but no result" is one SELECT over the index
and comes back as a dozen rows, where the same question answered from the
document means reading every record. The index is read-only by construction
(``index.query`` refuses anything but one SELECT), so the query tool cannot
become a write path by accident.

**Every tool returns a string an LLM can act on and raises nothing.** A tool
that raises ends a turn; a tool that says "that batch id names no batch —
here are the batch labels" lets the model fix its own call. Refusals name the
fix for the same reason.

This module is imported by the orchestrators' tool registries and imports none
of them: ``register_campaign_tools`` takes a ``_register_tool`` bound method,
the seam ``session_events.register_history_tools`` already uses. The campaign
package stays free of session, chat and orchestrator imports.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from . import index, schema
from .store import Campaign, CampaignError, ReadOnlyCampaign, find_campaign, open_campaign

logger = logging.getLogger(__name__)

#: Rows a single tool call may return. A tool that can return a thousand rows
#: is a tool that will, and the point of the index is to answer narrowly.
MAX_ROWS = 60


@dataclass
class ToolSpec:
    """One tool in the shape every registry's ``_register_tool`` takes."""
    func: Callable
    name: str
    description: str
    parameters: Dict[str, Any]
    required: List[str] = field(default_factory=list)


def build(campaign: Campaign) -> List[ToolSpec]:
    """The campaign tools bound to one campaign."""
    surface = CampaignToolSurface(campaign)
    return surface.specs()


def register_campaign_tools(register_tool: Callable, campaign_root: Any, *,
                            read_only: bool = False) -> List[str]:
    """Register the campaign tools on an orchestrator. Returns their names.

    ``register_tool`` is a tools class's ``_register_tool`` bound method —
    the same signature on all four orchestrators, and the same seam
    ``session_events.register_history_tools`` uses. Returns an empty list
    when there is no campaign at or above ``campaign_root``, so a session
    without a campaign keeps exactly the tools it had.

    Nothing here is allowed to break a session's startup: a campaign that
    cannot be opened costs the session these five tools and nothing else, so
    the failure is logged and swallowed. That is also what keeps the call
    site at each registry two lines instead of a copied try/except.
    """
    if not campaign_root:
        return []
    try:
        root = find_campaign(campaign_root)
        if root is None:
            return []
        campaign = open_campaign(root, read_only=read_only)
        # Read it once here: a half-finished hand edit should cost the
        # session these tools, not give it five whose every call fails.
        campaign.document()
        specs = build(campaign)
    except Exception as exc:                            # noqa: BLE001
        logger.warning("Campaign tools not registered (%s): %s",
                       type(exc).__name__, exc)
        return []
    names: List[str] = []
    for spec in specs:
        try:
            register_tool(
                func=spec.func, name=spec.name, description=spec.description,
                parameters=spec.parameters, required=spec.required)
        except Exception as exc:                        # noqa: BLE001
            # A registry whose signature drifted from the other three. Losing
            # the tool is the right cost; failing a session's construction is
            # not. `tests/test_campaign_stage3.py` pins the four signatures.
            logger.warning("Campaign tool %s not registered: %s", spec.name, exc)
            continue
        names.append(spec.name)
    logger.info("Campaign tools registered for %s: %s", root.name, ", ".join(names))
    return names


class CampaignToolSurface:
    """The five callables. Each returns a string; none raises."""

    def __init__(self, campaign: Campaign):
        self.campaign = campaign

    # ── specs ─────────────────────────────────────────────────────────────

    def specs(self) -> List[ToolSpec]:
        kinds = ", ".join(schema.KINDS)
        return [
            ToolSpec(
                func=self.campaign_overview,
                name="campaign_overview",
                description=(
                    "Orient yourself in this campaign: its id, objective, how "
                    "many batches / samples / experiments / datafiles / "
                    "results it holds, what is waiting on a person, and the "
                    "tables and columns campaign_find can query. Call this "
                    "before writing a query. Never read campaign.json "
                    "directly — it is large and these tools are the interface."),
                parameters={}),
            ToolSpec(
                func=self.campaign_find,
                name="campaign_find",
                description=(
                    "Ask the campaign a question as one read-only SQL SELECT "
                    "against its index (SQLite). This is how you answer a "
                    "join — which samples of a batch have data but no result, "
                    "which datafiles are unplaced, what a result was derived "
                    "from. Multi-valued fields (sample_ids, derived_from) are "
                    "separate link tables, so they are joinable; "
                    "campaign_overview lists every table with its exact "
                    "columns and is worth calling first. Writes are refused."),
                parameters={
                    "sql": {"type": "string",
                            "description": "One SELECT statement."},
                    "limit": {"type": "integer",
                              "description": f"Rows to return (max {MAX_ROWS})."},
                },
                required=["sql"]),
            ToolSpec(
                func=self.campaign_register,
                name="campaign_register",
                description=(
                    f"Add one record to the campaign. kind is one of {kinds}. "
                    "fields is a JSON object of that kind's fields — a batch "
                    "or sample needs a label, an experiment a title, a "
                    "datafile a path, a result a title. Reference other "
                    "records by their 8-character id (batch_id, "
                    "experiment_id, sample_ids, derived_from). Set "
                    "needs_review true when you placed something you are not "
                    "sure of, with review_note saying what to check — that is "
                    "how a person sees it rather than finding it later. "
                    "Returns the new id."),
                parameters={
                    "kind": {"type": "string", "enum": list(schema.KINDS),
                             "description": "The record kind."},
                    "fields": {"type": "string",
                               "description": "JSON object of the record's fields."},
                },
                required=["kind", "fields"]),
            ToolSpec(
                func=self.campaign_link,
                name="campaign_link",
                description=(
                    "Connect two existing records: add to_id to record_id's "
                    "list field (sample_ids or derived_from). Idempotent. Use "
                    "this to attach a sample to an experiment or to say what a "
                    "result was derived from, instead of re-registering a "
                    "record that already exists."),
                parameters={
                    "record_id": {"type": "string",
                                  "description": "The record to change."},
                    "to_id": {"type": "string",
                              "description": "The record to point at."},
                    "field": {"type": "string",
                              "enum": sorted(schema.MULTI),
                              "description": "Which list to append to."},
                },
                required=["record_id", "to_id", "field"]),
            ToolSpec(
                func=self.campaign_revise,
                name="campaign_revise",
                description=(
                    "Change fields on one existing record. changes is a JSON "
                    "object; null as a value removes the field, which is how a "
                    "review is cleared once you have placed the record "
                    '(\'{"needs_review": null, "review_note": null}\'). Use '
                    "this to correct a mis-ingested file rather than adding a "
                    "second record for the same thing."),
                parameters={
                    "record_id": {"type": "string",
                                  "description": "The record to change."},
                    "changes": {"type": "string",
                                "description": "JSON object of fields to set."},
                },
                required=["record_id", "changes"]),
        ]

    # ── the tools ─────────────────────────────────────────────────────────

    def campaign_overview(self) -> str:
        print("  ⚡ Tool: Reading the campaign overview...")
        try:
            doc_counts = self.campaign.counts()
            questions = self.campaign.open_questions()
            document = self.campaign.document()
        except CampaignError as exc:
            return f"The campaign could not be read: {exc}"

        lines = [f"Campaign '{document.get('id')}' — {document.get('title') or 'untitled'}"]
        if document.get("objective"):
            lines.append(f"Objective: {document['objective']}")
        lines.append("Records: " + ", ".join(
            f"{doc_counts[k]} {schema.TABLE[k]}" for k in schema.KINDS))
        lines.append(
            "Waiting on a person: "
            f"{len(questions['unplaced'])} datafile(s) with no sample, "
            f"{len(questions['needs_review'])} record(s) flagged for review, "
            f"{len(questions['planned'])} planned batch(es)/experiment(s) with "
            "nothing run yet.")
        if self.campaign.read_only:
            lines.append("This campaign belongs to another session: readable, "
                         "not writable.")
        try:
            lines.append("Queryable tables (campaign_find):")
            for table, columns in index.tables(self.campaign).items():
                lines.append(f"  {table}({', '.join(columns)})")
        except Exception as exc:                        # noqa: BLE001
            lines.append(f"The query index is unavailable ({exc}); the counts "
                         "above still hold.")
        return "\n".join(lines)

    def campaign_find(self, sql: str, limit: Optional[int] = None) -> str:
        print(f"  ⚡ Tool: Querying the campaign: {str(sql)[:90]}")
        try:
            capped = max(1, min(int(limit or MAX_ROWS), MAX_ROWS))
        except (TypeError, ValueError):
            capped = MAX_ROWS           # a limit that is not a number is no ask
        try:
            rows = index.query(self.campaign, sql, limit=capped)
        except index.QueryRefused as exc:
            return f"Query refused: {exc}"
        except Exception as exc:                        # noqa: BLE001
            return (f"The query failed: {exc}. Call campaign_overview for the "
                    "tables and columns that exist.")
        if not rows:
            return "No rows."
        body = json.dumps(rows, indent=2, ensure_ascii=False, default=str)
        tail = (f"\n({len(rows)} row(s); the limit is {capped} — narrow the "
                "query if there may be more.)") if len(rows) == capped else ""
        return body + tail

    def campaign_register(self, kind: str, fields: Any) -> str:
        print(f"  ⚡ Tool: Registering a {kind} in the campaign...")
        record, problem = _as_object(fields, "fields")
        if problem:
            return problem
        try:
            record_id = self.campaign.add(kind, record)
        except ReadOnlyCampaign as exc:
            return str(exc)
        except schema.SchemaError as exc:
            return (f"Refused: {exc}\nThe {kind} was not added. Fix the record "
                    "and call again; campaign_overview lists what exists.")
        except CampaignError as exc:
            return f"Refused: {exc}"
        return f"Registered {kind} {record_id}."

    def campaign_link(self, record_id: str, to_id: str, field: str) -> str:
        print(f"  ⚡ Tool: Linking {record_id} -> {to_id} ({field})...")
        try:
            record = self.campaign.link(record_id, to_id, field)
        except ReadOnlyCampaign as exc:
            return str(exc)
        except schema.SchemaError as exc:
            return f"Refused: {exc}"
        except CampaignError as exc:
            return f"Refused: {exc}"
        return (f"{record['_kind']} {record['id']}.{field} is now "
                f"{len(record.get(field) or [])} id(s).")

    def campaign_revise(self, record_id: str, changes: Any) -> str:
        print(f"  ⚡ Tool: Revising {record_id}...")
        edits, problem = _as_object(changes, "changes")
        if problem:
            return problem
        if not edits:
            return "No changes given."
        try:
            record = self.campaign.update(record_id, edits)
        except ReadOnlyCampaign as exc:
            return str(exc)
        except schema.SchemaError as exc:
            return f"Refused: {exc}\nNothing was changed."
        except CampaignError as exc:
            return f"Refused: {exc}"
        return (f"Updated {record['_kind']} {record['id']}: "
                + ", ".join(sorted(edits)) + ".")


def _as_object(value: Any, label: str) -> tuple:
    """A JSON object from a string or a dict. Models send both."""
    if isinstance(value, dict):
        return dict(value), None
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            return {}, f"{label} is not valid JSON ({exc})."
        if not isinstance(parsed, dict):
            return {}, f"{label} must be a JSON object, not a {type(parsed).__name__}."
        return parsed, None
    return {}, f"{label} must be a JSON object."
