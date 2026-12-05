"""The words SciLink's two chat surfaces share.

The React web UI and the terminal shell narrate the same agents, ask the
same questions and name the same things. This module is the one place those
words live: mode names and blurbs, autonomy levels, status badges, the
consent sentence, the stop messages, the "Enter accepts" hint and the
activity labels shown while a turn runs.

Python consumers import it. The frontend reads the generated
``webui/src/vocabulary.ts`` (``scripts/gen_vocabulary.py``), and
``tests/test_vocabulary_sync.py`` keeps the two identical, so a label
changed here without regenerating fails the suite instead of drifting.

No imports on purpose: the shell loads this before anything heavy.
"""

from __future__ import annotations

import copy

# Invisible marker (U+2063) the orchestrators append to a 💭 / 🤖 line when
# the printing agent is a meta-delegated specialist, so a capture that strips
# ANSI can still colour the specialist's narration differently.
THOUGHT_MARK = "⁣"
#: The fan-out coordinator marks its own lines with this invisible
#: character (U+2064, as THOUGHT_MARK is U+2063), put there by
#: ``fanout.coordinator_line``; both narration readers classify a marked
#: line as the visible ``fanout`` kind by the mark alone, never by wording
#: or by an emoji an agent may print too.
COORDINATOR_MARK = "\u2064"

# ── Modes ────────────────────────────────────────────────────────
# ``label`` is the legacy Streamlit tab label; ``name`` / ``emoji`` / ``blurb``
# are what the React welcome screen and the shell banner show.
# ``session_prefix`` names new session directories; ``legacy_prefixes`` are
# older CLI spellings that discovery still lists for resume. A new directory
# is a ``*_campaign_<ts>`` because it IS one — ``campaign.ensure_campaign``
# writes a campaign.json into it as it is created — and every ``*_session_``
# folder made before that stays resumable through the legacy list.
MODES = {
    "meta": {
        "key": "meta",
        "name": "Mission Control",
        "emoji": "🎛️",
        "label": "🧪 📋 ⚛️",
        "description": "Routes your research goal to the Analyze & Plan specialists",
        "blurb": ("Describe a goal — the meta-agent routes work to the analysis "
                  "and planning specialists and fuses the results"),
        "placeholder": "Message mission control...",
        "session_prefix": "meta_campaign",
        "legacy_prefixes": ["meta_session"],
        "autonomy_options": ["autopilot", "autonomous"],
        "stop_message": "Analysis stopped by user.",
    },
    "analyze": {
        "key": "analyze",
        "name": "Analyze",
        "emoji": "🔬",
        "label": "Analyze",
        "description": "Multi-modal data analysis",
        "blurb": ("Interpret experimental data — images, spectra, hyperspectral "
                  "cubes — with agentic fitting and reports"),
        "placeholder": "Message the analysis agent...",
        "session_prefix": "analysis_campaign",
        "legacy_prefixes": ["analysis_session"],
        "autonomy_options": ["co-pilot", "autopilot", "autonomous"],
        "stop_message": "Analysis stopped by user.",
    },
    "plan": {
        "key": "plan",
        "name": "Plan",
        "emoji": "📋",
        "label": "Plan",
        "description": "Experimental design & optimization",
        "blurb": ("Design experiments and optimization campaigns, grounded in "
                  "your papers, code, and data"),
        "placeholder": "Message the planning agent...",
        "session_prefix": "planning_campaign",
        "legacy_prefixes": ["planning_session", "campaign_session"],
        "autonomy_options": ["co-pilot", "autopilot", "autonomous"],
        "stop_message": "Planning stopped by user.",
    },
    "simulate": {
        "key": "simulate",
        "name": "Simulate",
        "emoji": "⚛️",
        "label": "Simulate",
        "description": "Submit and monitor DFT/MD simulations",
        "blurb": "Build structures and run DFT/MD simulations end to end",
        "placeholder": "Message the simulation agent...",
        "session_prefix": "simulation_campaign",
        "legacy_prefixes": ["simulation_session", "simulate_session"],
        "autonomy_options": ["co-pilot", "autopilot", "autonomous"],
        "stop_message": "Simulation stopped by user.",
    },
}

# ── Session status ───────────────────────────────────────────────
STATUS_LABELS = {
    "idle": "idle",
    "running": "running",
    "awaiting_input": "awaiting your input",
}
STATUS_BADGES = {
    "idle": "⚪ idle",
    "running": "🟢 running",
    "awaiting_input": "🟠 awaiting your input",
}

# Spinner label when the narration has no recognizable milestone yet.
DEFAULT_ACTIVITY = "Agent is working…"

# ── Names of things ──────────────────────────────────────────────
NAMES = {
    "meta": "Mission control",
    "specialist": "Specialist",
    "delegation": "Delegation",
    "candidate": "Candidate",
    "judge_pick": "Judge's pick",
    "branch": "Branch",
    "turn": "Turn",
    "verbose_section": "Verbose output",
    "verbose_toggle": "Show verbose output",
    "stop": "Stop agent",
    "start_session": "Start Session",
    "resume_session": "Resume Session",
    "resume_past": "Resume past session",
}

# ── The campaign ─────────────────────────────────────────────────
# What a session's samples, experiments, data and results are CALLED.
# ``scilink campaign`` prints these words and the web UI renders them, so a
# record kind is named once: the views in ``scilink/campaign/views.py``
# return ids and kinds, never labels.
#
# ``blurb`` is the one sentence that says what the kind is FOR — the thing a
# person reads once and then never has to ask again (why a batch exists at
# all, say). Keep it to a line; the schema's own docstrings carry the rest.
CAMPAIGN = {
    "name": "Campaign",
    "emoji": "🗂️",
    "blurb": ("The samples, the experiments run on them, their data and the "
              "results derived from it — beside the session as plain text"),
    "kinds": {
        "batch": {
            "one": "Batch", "many": "Batches", "emoji": "🧺",
            "blurb": ("Samples made or received together — the provenance a "
                      "later result cannot reconstruct on its own"),
        },
        "sample": {
            "one": "Sample", "many": "Samples", "emoji": "🧫",
            "blurb": "One thing an experiment can be run on",
        },
        "experiment": {
            "one": "Experiment", "many": "Experiments", "emoji": "🔬",
            "blurb": "What was done, to which samples",
        },
        "datafile": {
            "one": "Data file", "many": "Data files", "emoji": "📄",
            "blurb": "A measured file, placed on the sample it measures",
        },
        "result": {
            "one": "Result", "many": "Results", "emoji": "📈",
            "blurb": "Something derived from the data: a figure, a table, a report",
        },
    },
    # The panel's five views. These were spelled in the panel itself, which
    # is what this file exists to prevent: renaming "Status" to "Summary"
    # should be one word in one place, not a search through a .tsx.
    # ``trays`` carries a count in the surface, so the word is the stem.
    "views": {
        "status": "Summary",
        "trays": "Waiting",
        "browse": "Records",
        "notebook": "Lab notebook",
        "query": "Query",
    },
    # Opening one record. ``back`` leaves the record and returns to the list
    # it was opened from — a button above the name, not a close link beside
    # it, because the record is a page here rather than a dismissable card.
    "record": {
        "back": "Back",
        "fields": "Fields",
        "related": "Related",
        "preview": "Preview",
        "no_path": "This record names no file.",
        "missing": "The file this record names is not on disk.",
        "outside": ("The file is registered outside this campaign, so it is "
                    "not served here. Its path is above."),
        "unsupported": "No inline preview for this kind of file.",
    },
    # Record statuses, as the schema spells them (campaign/schema.py).
    "statuses": {
        "planned": "planned",
        "prepared": "prepared",
        "running": "running",
        "consumed": "consumed",
        "done": "done",
        "abandoned": "abandoned",
    },
    # The three open-question trays. ``empty`` is what the tray says when it
    # has nothing in it, which is the normal state and should read like it.
    "trays": {
        "unplaced": {
            "title": "Unplaced data",
            "one": "data file with no sample or experiment",
            "many": "data files with no sample or experiment",
            "empty": "Every data file is placed.",
        },
        "needs_review": {
            "title": "Needs review",
            "one": "record an agent was unsure about",
            "many": "records an agent was unsure about",
            "empty": "Nothing is waiting to be checked.",
        },
        "planned": {
            "title": "Planned, not run",
            "one": "planned batch or experiment with nothing run",
            "many": "planned batches and experiments with nothing run",
            "empty": "Nothing is planned and waiting.",
        },
    },
    # How a new record's id is minted (campaign/ids.py). A campaign-level
    # choice, because ids are transcribed by hand off vials and plates and a
    # campaign whose ids change shape halfway through is worse than either.
    "ids": {
        "title": "Record ids",
        "blurb": ("Batch ids start with B and sample ids with S. Existing "
                  "records keep the ids they were minted with."),
        "styles": {
            "random": {
                "label": "Random",
                "blurb": "Eight characters, no resemblance to the label",
            },
            "reflect": {
                "label": "Reflect the label",
                "blurb": ("Up to four characters of the label, then random — "
                          "A1 becomes SA1…"),
            },
        },
    },
    "questions_empty": "Nothing is waiting on you.",
    "no_campaign": ("This session has no campaign. `scilink campaign init "
                    "<id>` creates one here."),
    # The narrative a person writes. Distinct from the ingest inbox, which is
    # the FOLDER of the same word — the two are named apart on purpose.
    "notebook": {
        "title": "Lab notebook",
        "blurb": "What happened, in your own words",
        "placeholder": "What did you do today, and what did you see?",
        "save": "Save notebook",
        "saved": "Saved",
        "empty": "Nothing written yet.",
        "truncated": "Showing the first part of a long notebook.",
    },
    "folders": {
        "inbox": {"title": "Inbox", "blurb": "Drop measured files here to ingest them"},
        "outputs": {"title": "Outputs", "blurb": "Finished figures, reports and tables"},
    },
    # The schema browser's query box.
    "query": {
        "title": "Query",
        "placeholder": "SELECT * FROM samples LIMIT 20",
        "blurb": "One SELECT over the campaign's tables",
        "unavailable": "The index could not be built, so queries are off.",
        "no_rows": "No rows.",
    },
}


# ── Sentences ────────────────────────────────────────────────────
# The code-execution consent: the web checkbox and the shell's startup
# confirmation show the same sentence.
CONSENT_TEXT = ("I understand that the agents will execute generated "
                "Python code on this machine")

# The disclaimer a person reads before starting, beside the consent: the web
# sidebar folds it under the checkbox, the shell prints it with its startup
# question. The words are docs/disclaimer.md's, verbatim; tests/
# test_vocabulary_sync.py holds the two together.
DISCLAIMER = {
    "title": "Disclaimer",
    "paragraphs": [
        "This material was prepared as an account of work sponsored by an "
        "agency of the United States Government. Neither the United States "
        "Government nor the United States Department of Energy, nor the "
        "Contractor, nor any of their employees, nor any jurisdiction or "
        "organization that has cooperated in the development of these "
        "materials, makes any warranty, express or implied, or assumes any "
        "legal liability or responsibility for the accuracy, completeness, or "
        "usefulness of any information, apparatus, product, software, or "
        "process disclosed, or represents that its use would not infringe "
        "privately owned rights.",
        "Reference herein to any specific commercial product, process, or "
        "service by trade name, trademark, manufacturer, or otherwise does not "
        "necessarily constitute or imply its endorsement, recommendation, or "
        "favoring by the United States Government or any agency thereof, or "
        "Battelle Memorial Institute. The views and opinions of authors "
        "expressed herein do not necessarily state or reflect those of the "
        "United States Government or any agency thereof.",
    ],
    "attribution": [
        "PACIFIC NORTHWEST NATIONAL LABORATORY",
        "operated by",
        "BATTELLE",
        "for the",
        "UNITED STATES DEPARTMENT OF ENERGY",
        "under Contract DE-AC05-76RL01830",
    ],
}

# How both surfaces tell the user that the empty answer accepts as-is:
# ``{accept}`` is the presenter's accept label ("Approve plan", ...).
ENTER_ACCEPTS_HINT = "Enter = {accept}"

# ── Questions ────────────────────────────────────────────────────
# A question that carries a ``subject`` (scilink.hitl) is presented from its
# ``kind``: the widget that makes the decision, and the words on it. Keyed
# by kind, with "<kind>/<origin.stage>" overriding for a gate whose words
# differ. The reply contracts are the gates' own and do not change here:
# free text or "" (accept) on the text widgets, "keep" / "" on keep_revert,
# a candidate number or "" (the judge's pick) on the pickers, "y" / "no" on
# confirm.
QUESTION_WIDGETS = {
    "free_text": "generic",
    "review_plan": "generic",
    "approve_or_revise": "generic",
    "review_fit": "generic",
    "review_result": "generic",
    "review_metrics": "generic",
    "code_review": "code_review",
    "dataset_description": "dataset_description",
    "keep_or_revert": "keep_revert",
    "bestofn_select": "bestofn",
    "plan_candidate_select": "plan_candidates",
    "consensus_select": "bestofn",
    "confirm": "confirm",
}

QUESTION_LABELS = {
    "default": {"input": "Your feedback (optional):",
                "submit": "Submit feedback", "accept": "Accept as-is"},
    "review_plan": {"input": "Your plan feedback (optional):",
                    "submit": "Request changes", "accept": "Approve plan"},
    "approve_or_revise": {"input": "Your plan feedback (optional):",
                          "submit": "Request changes", "accept": "Approve plan"},
    "review_fit": {"input": "Your fit feedback (optional):",
                   "submit": "Request changes", "accept": "Accept fit"},
    "review_result": {"input": "Your feedback on the result (optional):",
                      "submit": "Request changes", "accept": "Accept result"},
    "review_metrics": {"input": "Your extraction feedback (optional):",
                       "submit": "Request changes", "accept": "Approve extraction"},
    "code_review": {"input": "Your code feedback (optional):",
                    "submit": "Request changes", "accept": "Approve code"},
    "approve_or_revise/code_review": {"input": "Your code feedback (optional):",
                                      "submit": "Request changes", "accept": "Approve code"},
    "dataset_description": {"input": "Describe your data (optional):",
                            "submit": "Submit description",
                            "accept": "Skip (let agent guess)"},
    "keep_or_revert": {"keep": "Keep user-guided fit",
                       "revert": "Revert to original fit"},
    "keep_or_revert/consistency_result": {"keep": "Use the consensus result",
                                          "revert": "Keep the independent result"},
    "keep_or_revert/plan_reopen": {"keep": "Adopt the revision",
                                   "revert": "Keep my approved plan",
                                   "input": "Adopt it with changes (optional):",
                                   "submit": "Adopt with changes"},
    "bestofn_select": {"select": "Select the candidate to lock:",
                       "use": "Use selected",
                       "accept": "Accept judge's pick (Candidate {pick})"},
    "plan_candidate_select": {"select": "Select the plan candidate to proceed with:",
                              "use": "Use selected plan",
                              "accept": "Accept judge's pick (Candidate {pick})"},
    "consensus_select": {"select": "Select the model to apply to every re-fitted unit:",
                         "use": "Use selected for all",
                         "accept": "Keep the independent results"},
    "confirm": {"confirm": "Confirm", "cancel": "Cancel"},
    "confirm/fanout_confirm": {"confirm": "🔀 Launch parallel analysis",
                               "cancel": "Cancel"},
}
# The one-click reply that restores an auto-corrected plan as authored.
REVERT_REPAIR_LABEL = "Revert auto-correction"

# Meta → specialist handoff banners (line prefixes in the narration).
HANDOFF_PREFIXES = [
    "🧪 Delegating to",
    "📋 Delegating to",
    "⚛️ Delegating to",
    "🧬 Fusing delegations",
]

# ── Activity labels ──────────────────────────────────────────────
# Templates for the one-line "what is it doing now" derived from the
# narration tail (``scilink.ui.narration.current_activity`` and its TS twin).
# The regexes live in code — the two dialects differ — but the words live
# here, so the label a milestone produces is the same on both surfaces.
ACTIVITY_LABELS = {
    "writing_response": "Writing response…",
    "waiting_for": "Waiting for the {who}…",
    "waiting_for_input": "Waiting for your input…",
    "wrapping_up": "Wrapping up…",
    "escalating": "Escalating to {n} parallel candidates…",
    "writing_code": "Writing analysis code…",
    "writing_code_attempt": "Writing analysis code (attempt {n})…",
    "executing_code": "Executing analysis code…",
    "executing_code_attempt": "Executing analysis code (attempt {n})…",
    "executing_script": "Executing analysis script…",
    "executing_script_attempt": "Executing analysis script (attempt {n})…",
    "visual_qc": "Visual QC · {target}",
    "reviewing": "Reviewing {target}",
    "verification": "Verification {i}/{n}…",
    "verification_annealing": "Verification {i}/{n} · annealing level {level}…",
    "correcting": "Correcting the script (attempt {n})…",
    "applying_feedback": "Applying your feedback to the script…",
    "delegating": "Delegating to {target}",
    "analyzing": "Analyzing {target}",
    "attempt": "Attempt {n} · {label}",
    "candidate": "Candidate {n} · {label}",
    # the fan-out coordinator's own milestones
    "holding": "Holding '{label}' (memory or provider)",
    "memory_guard": "Memory guard · cancelling '{label}'",
    "rerun": "Running '{label}' again, alone",
}


# ── Helpers ──────────────────────────────────────────────────────

# The dollar estimate of model calls (``scilink.pricing``), as every surface
# words it. The note is the web's tooltip on the figure; the terminal shows
# the figure alone and its reference says what it is.
COST_WORDS = {
    "figure": "≈ {amount}",
    "partial": "{figure} for {priced} of {calls} calls",
    "note": "estimate at the provider's list prices, not a bill",
}


def mode_keys() -> list:
    return list(MODES)


def mode(key: str) -> dict:
    """The mode record, or a KeyError naming the valid keys."""
    try:
        return MODES[key]
    except KeyError:
        raise KeyError(f"unknown mode {key!r}; one of {', '.join(MODES)}") from None


def autonomy_options(key: str) -> list:
    return list(mode(key)["autonomy_options"])


def stop_message(key: str) -> str:
    return MODES.get(key, MODES["analyze"])["stop_message"]


def session_prefixes(key: str) -> list:
    """Canonical prefix first, then the legacy spellings discovery still lists."""
    m = mode(key)
    return [m["session_prefix"], *m["legacy_prefixes"]]


def record_kind(kind: str) -> dict:
    """What a campaign record kind is called (unknown kinds: the key itself)."""
    known = CAMPAIGN["kinds"].get(kind)
    if known:
        return dict(known)
    return {"one": kind, "many": kind, "emoji": "•", "blurb": ""}


def record_kind_label(kind: str, count: int = 1) -> str:
    """The kind's name, singular or plural for ``count``."""
    words = record_kind(kind)
    return words["one"] if count == 1 else words["many"]


def tray_words(tray: str) -> dict:
    """The words for one open-question tray (unknown trays: the key itself)."""
    known = CAMPAIGN["trays"].get(tray)
    if known:
        return dict(known)
    return {"title": tray, "one": tray, "many": tray, "empty": ""}


def question_widget(kind: str) -> str:
    """The decision widget for a question kind (unknown kinds: generic)."""
    return QUESTION_WIDGETS.get(kind, "generic")


def question_labels(kind: str, stage: str = "") -> dict:
    """The words on a question's widget: the kind's set, overridden by the
    gate's own ("<kind>/<stage>") when it has one; a kind without a set
    gets the default text-widget words."""
    labels = dict(QUESTION_LABELS.get(kind) or QUESTION_LABELS["default"])
    if stage:
        labels.update(QUESTION_LABELS.get(f"{kind}/{stage}") or {})
    return labels


def as_json() -> dict:
    """Everything the frontend needs, JSON-shaped (deep-copied)."""
    return copy.deepcopy({
        "modes": MODES,
        "status_labels": STATUS_LABELS,
        "status_badges": STATUS_BADGES,
        "default_activity": DEFAULT_ACTIVITY,
        "names": NAMES,
        "campaign": CAMPAIGN,
        "consent_text": CONSENT_TEXT,
        "disclaimer": DISCLAIMER,
        "enter_accepts_hint": ENTER_ACCEPTS_HINT,
        "question_widgets": QUESTION_WIDGETS,
        "question_labels": QUESTION_LABELS,
        "revert_repair_label": REVERT_REPAIR_LABEL,
        "thought_mark": THOUGHT_MARK,
        "coordinator_mark": COORDINATOR_MARK,
        "handoff_prefixes": HANDOFF_PREFIXES,
        "activity_labels": ACTIVITY_LABELS,
        "cost_words": COST_WORDS,
    })
