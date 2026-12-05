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

Stage 1 of ``docs/proposals/campaign-layer.md``: the schema, the store, ID
minting and the index. Ingest, the agent tool surface and the web UI are
later stages — nothing here reads or writes an agent prompt yet.
"""

from __future__ import annotations

from . import ids, index, schema, store
from .schema import (BATCH, DATAFILE, EXPERIMENT, KINDS, RESULT, SAMPLE,
                     SchemaError, validate)
from .store import (Campaign, CampaignError, ReadOnlyCampaign, campaign_path,
                    discover, exists, init, open_campaign)

__all__ = [
    "BATCH", "SAMPLE", "EXPERIMENT", "DATAFILE", "RESULT", "KINDS",
    "Campaign", "CampaignError", "ReadOnlyCampaign", "SchemaError",
    "campaign_path", "discover", "exists", "ids", "index", "init",
    "open_campaign", "schema", "store", "validate",
]
