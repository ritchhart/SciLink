"""What an agent may not WRITE, in one place for all three modes.

Two files in a campaign are owned by somebody other than the agents' file
tools, for two different reasons:

``campaign.json`` is written under a lock after validation. A text tool
would write it without either, so a record an agent is adding at the same
moment is lost and a malformed document is accepted. The agents have five
tools that do it properly (``campaign_register`` / ``campaign_link`` /
``campaign_revise``, with ``campaign_find`` and ``campaign_overview`` for
reading).

``notebook.md`` is **the person's**. It is the lab record: what they did,
in their own words, and the ingest layer's most important source of
ground truth about what a file means. An agent already has the metadata,
the file system, the run records and the campaign itself — it has no need
to write prose into a human's notebook, and a record a person did not
write is worse than no record, because it is indistinguishable from one
they did. So the notebook is **read-only to agents**: every read path
stays open (ingest reads the notebook FILES, a file tool can read the
narrative, ``notebook_view`` returns it), and every write path refuses.

This module holds that rule rather than any one orchestrator, because the
three modes each have their own copy of ``save_file`` / ``append_file`` /
``edit_file`` / ``rename_file`` and a guard in one of them is a guard
nowhere. The refusal is a JSON string because that is what a file tool
returns.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from .store import CAMPAIGN_FILE, NOTEBOOK_FILE

_MESSAGES = {
    CAMPAIGN_FILE: (
        f"{CAMPAIGN_FILE} is the campaign's source of truth and is written "
        "under a lock after validation. Use campaign_register / "
        "campaign_link / campaign_revise, which do both; campaign_find and "
        "campaign_overview answer questions about it."),
    NOTEBOOK_FILE: (
        f"{NOTEBOOK_FILE} is the lab notebook: the person's own record of "
        "what they did, and the ground truth ingest reads a file's meaning "
        "from. It is readable, never writable by an agent — a note nobody "
        "wrote cannot be told from one they did. Record what you found as a "
        "campaign result (campaign_register), or say it in your answer."),
}


def write_refusal(path: Any) -> Optional[str]:
    """A JSON refusal when ``path`` names a campaign-owned file, else None.

    Matched on the file NAME, like every other guard on these tools: the
    tools resolve a bare filename against the session directory, so a name
    is what they are given and a path is what they build.
    """
    name = Path(str(path or "")).name
    message = _MESSAGES.get(name)
    if message is None:
        return None
    return json.dumps({"status": "declined", "message": message})


def is_campaign_owned(path: Any) -> bool:
    """Whether writing ``path`` is refused. For callers that want the fact."""
    return Path(str(path or "")).name in _MESSAGES
