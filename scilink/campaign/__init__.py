"""The campaign: samples, the experiments run on them, their data and results.

A campaign is the unit scientific work is organised in, and it outlives any
one chat session. So this package stays free of session, chat and orchestrator
imports — ``scilink/live/`` keeps the same rule for the same reason: a
campaign must be readable without constructing an agent, which is what lets
``scilink campaign show`` and a cross-campaign query work at all.

    campaign.json      the source of truth: plain text, hand-editable, diffable
    campaign.sqlite    a disposable projection of it, for joins
    notebook/          the ingest inbox
    outputs/           the finished figures, reports and tables

One campaign per session, and a session writes only its own. Reading another
campaign is supported (``open_campaign(root, read_only=True)``); writing to
one is not.

Stages 1-5 of ``docs/proposals/campaign-layer.md``: the schema, the store, ID
minting, the index, the pluggable content readers, the ingest pass, the
adoption of agent run records (``runs.py``), an approved plan's planned rows
(``plans.py``), the agent tool surface (``tools.py``) and the views both
human surfaces read (``views.py``).

``views.py`` is where a surface's content is decided: pure functions from a
campaign to a JSON-able dict, so ``scilink campaign`` prints what the web UI
renders rather than each computing its own answer.

The package imports no orchestrator, and the three hooks into one are all
shaped the same way: a function here takes what the caller already has (a
``_register_tool`` bound method, a list of run records, a list of planned
experiments), finds the campaign above the caller's directory, and returns
None when there is none — so a session without a campaign behaves exactly as
it did. The web UI is the last stage.
"""

from __future__ import annotations

from . import (guard, ids, index, ingest, plans, readers, runs, schema, store,
               tools, views)
from .ingest import IngestBlocked, IngestPlan, Proposal
from .schema import (BATCH, DATAFILE, EXPERIMENT, KINDS, RESULT, SAMPLE,
                     SchemaError, validate)
from .store import (Campaign, CampaignError, ReadOnlyCampaign, campaign_path,
                    discover, ensure_campaign, exists, find_campaign, init,
                    open_campaign)

__all__ = [
    "BATCH", "SAMPLE", "EXPERIMENT", "DATAFILE", "RESULT", "KINDS",
    "Campaign", "CampaignError", "IngestBlocked", "IngestPlan", "Proposal",
    "ReadOnlyCampaign", "SchemaError",
    "campaign_path", "discover", "ensure_campaign", "exists", "find_campaign",
    "guard", "ids", "index", "ingest", "init", "open_campaign", "plans",
    "readers", "runs", "schema", "store", "tools", "validate", "views",
]
