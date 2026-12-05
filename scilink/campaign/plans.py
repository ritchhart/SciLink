"""What an approved plan leaves in the campaign: rows with nothing run yet.

The stated problem this layer exists for is that *progress gets lost or
forgotten about*, and the plainest case is a plan the human approved and
nobody executed. ``open_questions()["planned"]`` is the query that surfaces
those, so the plan has to put rows there — which is all this module does.

Two deliberate limits:

**Experiments only; a plan mints no samples and no batch.** A batch is
"samples linked temporally and/or spatially" — the same plate, the same prep,
the same day — and an approved plan on paper does not yet know any of that.
Minting a batch at approval would record provenance that nobody observed, and
provenance is exactly the thing that cannot be fixed later. Ingest mints the
batch when the data arrives, and the human (or an agent through
``campaign_link``) connects it to the planned experiment it answers.

**The experiments arrive already extracted.** This takes a list of plain
``{"title", "hypothesis", "protocol_ref"}`` dicts, never a plan document:
plan mode owns the plan schema (``parser_utils.plan_experiments`` is the
accessor), and a second reader of that shape is what the ratchet in
``tests/test_plan_payload_accessors.py`` exists to prevent.

Re-approving a refined plan is not a new set of experiments. Rows are keyed
on (title, plan_iteration), so approving iteration 3 after iteration 2 adds
only what iteration 3 actually introduced.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Sequence

from . import schema

logger = logging.getLogger(__name__)

#: Titles longer than this are stored truncated — a title is a label, and an
#: authoring model will happily write a paragraph into one.
MAX_TITLE = 300


def register_planned(base_dir: Any, experiments: Sequence[Dict[str, Any]], *,
                     iteration: Optional[int] = None,
                     protocol_ref: Optional[str] = None,
                     ) -> Optional[Dict[str, Any]]:
    """Register an approved plan's experiments as ``planned`` rows.

    Returns ``{"ids": [...], "skipped_existing": n}``, or None when the
    session has no campaign. Never raises: approval has already happened when
    this is called, and a campaign that refuses a row must not unsettle a
    settled plan.
    """
    wanted = [e for e in (experiments or []) if isinstance(e, dict)]
    if not wanted:
        return None
    try:
        from .store import find_campaign, open_campaign
        root = find_campaign(base_dir)
        if root is None:
            return None
        campaign = open_campaign(root)
        return _write(campaign, wanted, iteration=iteration,
                      protocol_ref=protocol_ref)
    except Exception as exc:                            # noqa: BLE001
        logger.warning("Planned experiments not registered in the campaign "
                       "at %s: %s", base_dir, exc)
        return None


def _write(campaign, experiments: Sequence[Dict[str, Any]], *,
           iteration: Optional[int], protocol_ref: Optional[str]) -> Dict[str, Any]:
    taken = {(r.get("title"), r.get("plan_iteration"))
             for r in campaign.records(schema.EXPERIMENT)}
    pending: List[Dict[str, Any]] = []
    skipped = 0
    for entry in experiments:
        title = str(entry.get("title") or "").strip()[:MAX_TITLE]
        if not title:
            skipped += 1
            continue
        if (title, iteration) in taken:
            skipped += 1
            continue
        taken.add((title, iteration))
        row: Dict[str, Any] = {
            "title": title, "status": "planned", "source": "plan",
            "plan_iteration": iteration,
            "protocol_ref": entry.get("protocol_ref") or protocol_ref,
        }
        # What the row is FOR, which is what makes it readable later. A
        # planned experiment is never flagged needs_review: it is waiting to
        # be run, not waiting to be checked.
        hypothesis = str(entry.get("hypothesis") or "").strip()
        if hypothesis:
            row["hypothesis"] = hypothesis[:2000]
        pending.append(row)

    ids = campaign.add_many(schema.EXPERIMENT, pending) if pending else []
    return {"ids": ids, "skipped_existing": skipped}
