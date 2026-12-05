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

Stages 1-3 of ``docs/proposals/campaign-layer.md``: the schema, the store, ID
minting, the index, the pluggable content readers, the ingest pass, the
adoption of agent run records (``runs.py``) and the agent tool surface
(``tools.py``). ``tools.register_on`` takes a tool registry and calls its
``_register_tool`` — duck-typed on purpose, so the orchestrators import this
package and it imports none of them. The web UI is a later stage.
"""

from __future__ import annotations

from . import ids, index, ingest, readers, runs, schema, store, tools
from .ingest import IngestBlocked, IngestPlan, Proposal
from .schema import (BATCH, DATAFILE, EXPERIMENT, KINDS, RESULT, SAMPLE,
                     SchemaError, validate)
from .store import (Campaign, CampaignError, ReadOnlyCampaign, campaign_path,
                    discover, exists, find_campaign, init, open_campaign)

__all__ = [
    "BATCH", "SAMPLE", "EXPERIMENT", "DATAFILE", "RESULT", "KINDS",
    "Campaign", "CampaignError", "IngestBlocked", "IngestPlan", "Proposal",
    "ReadOnlyCampaign", "SchemaError",
    "campaign_path", "discover", "exists", "find_campaign", "ids", "index",
    "ingest", "init", "open_campaign", "readers", "runs", "schema", "store",
    "tools", "validate",
]
