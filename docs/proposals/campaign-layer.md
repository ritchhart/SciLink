# Proposal: the campaign is a thing, not a folder

Status: drafted 2026-12-04 on `feature-campaign-visualization`, revised with
the decisions under "Settled". **All six stages are implemented** —
`scilink/campaign/` (schema, store, ids, index, readers, ingest, runs, plans,
tools, views, guard), `scilink campaign
init/list/show/questions/browse/get/notebook/set/add/link/ingest/adopt/query/tables`
with `--json` on every read command, the five agent tools on all four
orchestrators, automatic adoption and planned-row registration on the
orchestrators' own paths, a session directory created AS a campaign, thirteen
endpoints in `scilink/server/campaign_api.py`, a Campaign tab over them, and
270 tests across `tests/test_campaign_store.py`,
`tests/test_campaign_ingest.py`, `tests/test_campaign_stage3.py`,
`tests/test_campaign_stage4.py`, `tests/test_campaign_stage5.py`,
`tests/test_campaign_stage6.py` and `tests/test_campaign_stage7.py` — each
stage checked against the campaign below; see "What the schema check against
the real campaign showed", "What ingest did to the real notebook folder",
"What adoption did to the agents' own outputs", "What stage 4 did on a
mirror of the real session", "What stage 5 measured", "What driving the
panel showed" and "What the first driven session asked for" (typed ids,
per-kind columns and the record's file pane, after a person used it). Two claims in
the original draft were WRONG and are corrected in place where they were
made, with what was measured instead: the stage-4 derive-directory fix (it
was already on `main`) and `files_produced` becoming ids (it must not).
The measurements below are from one real campaign
(`meta_session_20261012_151701`, aqueous phosphate lanthanide separations
screening: 20 delegations, 29 analysis result directories, 767 files, 107 MB,
mid-October to early December 2026) and from the code on `main` at e26a6a9b.

A campaign — a sample set, the experiments run on it, the data those produced
and the results derived from that data — is the unit scientific work is
actually organised in. In SciLink today it is a side effect: a session
directory, a chat history, and a set of agent-chosen subfolders. It cannot be
listed, queried, resumed by name, or shown to a person, and nothing but the
chat log says that a `.csv` dropped in November belongs to a sample first
prepared in October. This proposal gives the campaign an explicit schema, a
file layout, an ingest path, and an agent-facing query surface, and makes it
the primary object in the web UI.

**This is not a fourth mode.** The mode universe stays at three. The campaign
layer sits *under* all three, like `scilink/live/`: plan, analyze and simulate
read and write it through tools, and none of them owns it.

## The problem, measured

The campaign's own records already contain nearly every field this proposal
asks for. They are written where they cannot be read.

**Lineage is recorded twice, and the readable copy is thrown away.** When a
derivation runs, `analysis_results` gets a structured
`"derived_from": <parent analysis_id>`
(`analysis_orchestrator_tools.py:2241`). The output *directory* is named
separately, from the source file's name truncated to 30 characters
(`analysis_orchestrator_tools.py:2228`). When the source of a derivation is
itself a derivation, that prefix stacks, so the campaign contains:

```
analysis/results/derive_derive_derive_derive_derive_tu_derive_20261112_140155_023
```

Five `derive_` prefixes and no remaining indication of what was derived. The
provenance was captured correctly in the record and lost in the name. This one
directory is the proposal in miniature: the data exists, the projection of it
that a human or an agent would read does not.

**The delegation ledger is undistilled, not stale.** It is 396 KB — the entire
`checkpoint.json` apart from six short scalars — across 20 entries, ~20 KB
each. Where it goes:

| field | total | per entry |
|---|---|---|
| `files_produced` | 134.6 KB | 6.9 KB |
| `task` | 107.5 KB | 5.5 KB |
| `summary` | 106.4 KB | 5.4 KB |
| `warnings` | 26.5 KB | 1.4 KB |
| `key_findings` | **2 bytes** | — |

`files_produced` on the largest entry is **226 absolute paths** — `run_log.json`
beside `heatmaps.png` beside intermediate PNGs, with nothing marking which of
them anyone was meant to look at. `task` is the delegation prompt stored
verbatim. And `key_findings`, the one field whose purpose is to carry the
distilled result forward, is **empty on all 20 entries** — both orchestrators
have code to populate it (`analysis_orchestrator.py:1677`,
`planning_orchestrator.py:1658`) and in this campaign neither did.

So the ledger is not a log of what happened. It is an archive of what was said,
with the summary field unfilled. A campaign database is what lets it shrink: a
ledger entry should carry a handful of record IDs, not 226 paths.

**The human already maintains the missing index by hand.** In
`uploads/Notebook/` (an ad-hoc folder, nothing in the codebase reads it):

```
101426_DyTurbidityScreen.skax
101426_DyTurbidityScreen_16h_sonicated.skax
101426_Phosphate_Campaign_Notebook.txt
...
120126_DyNO33_PAA_pH.csv
```

`MMDDYY_Descriptor`, consistent across two months and three instruments, plus a
running `*_Campaign_Notebook.txt`. The convention is stable, machine-parseable,
and completely invisible to the system.

## What already exists and should be extended

Four seams mean this is mostly a joining job, not a greenfield one.

1. **`planning/deliverables.json`** — a ledger of marked outputs,
   `{path, title, deliverable}`, 20 entries in this campaign. Agents already
   volunteer their finished artifacts through `record_deliverable()`
   (`planning_agents/user_interface.py:23`); `load_deliverables()` reads them
   back by rglob (`:48`). This is the "results" table with three columns.
   Adding fields is backward compatible — existing entries simply lack them.
2. **`analysis_results[].derived_from` / `sources`** — the lineage edges,
   already structured, already written.
3. **`session_meta.json`** — `{"name": ..., "named_by": "agent"}`. The
   campaign's identity field has somewhere to live.
4. **`session_prefixes()` with `legacy_prefixes`** (`scilink/ui/vocabulary.py:314`)
   — the rename seam, already exercised: planning sessions carry
   `legacy_prefixes: ["campaign_session"]`, so a prefix has been renamed here
   before without breaking resume.

## Schema

Five record types and one edge type. Deliberately small; this is an index over
the filesystem, not a LIMS.

```
campaign     id, title, objective, created, status, notebook_paths[]
batch        id, label, description{}, planned_count?, plan_iteration?,
             planned|prepared|abandoned, created
sample       id, label, batch_id?, planned|prepared|consumed|abandoned,
             description{}, created, source (plan iteration | ingest | manual)
experiment   id, title, sample_ids[], protocol_ref?, plan_iteration?,
             planned|running|done|abandoned, performed_on, instrument?
datafile     id, path, kind (raw|processed|figure|report|script|intermediate),
             sample_ids[], experiment_id?, sha256?, ingested, mtime
result       id, title, path, kind, experiment_id?, sample_ids[],
             derived_from[] (datafile|result ids), analysis_id?, verdict?
```

**No `batch_ids[]` anywhere.** An experiment may operate on a subset of a
batch, or across several, and `sample_ids[]` already says exactly which — so a
batch link is derivable (`sample_ids → sample.batch_id`) and storing it too
would be a second answer to the same question. Queries by batch go through the
join.

`derived_from` is the lineage edge, populated from `analysis_results` rather
than from directory names.

**Experiments carry the meaning; batches carry the provenance.** An experiment
is the semantic unit and is deliberately broad — an analysis, a treatment, an
instrument run. A batch is narrower and structural: a set of samples linked
*temporally and/or spatially*, which is the provenance that cannot be
reconstructed later (same plate, same prep, same day). Neither subsumes the
other, and the status view keys open work to **experiments**, because that is
what a person has or has not done.

**Batches, not parent samples.** An earlier draft had
`sample.parent_sample_id`, which is ambiguous — it reads as "this aliquot came
from that stock" but gets used for "these are the 24 wells of one plate", and
the two need different queries. A **batch** is the flexible grouping: replicates,
a matrix of conditions, wells of a plate, parallel arms of one experiment.
Samples are grouped by sharing a `batch_id`, and a batch carries its own label
and description because it is the thing a human names ("the Nd PAA plate") and
the thing a plan can declare before any sample physically exists. A genuine
aliquot-of relationship, if it turns out to be needed, is a `derived_from`-style
edge and not this field. (Called `batch_sample_id` in discussion; written
`batch_id` here since it references a `batch` row.)

`description{}` rather than `composition{}` — an open dict, because what
identifies a sample is as often a treatment, a geometry, a provenance or a
substrate as it is a composition, and a field named for one of those invites an
ingest agent to force the others into it.

**A datafile is per sample; a reduction is a result.** This is the line between
the two record types, and it is sharp enough to implement. Ingest **splits** a
multi-sample acquisition — a plate-reader export covering 24 wells — into one
`datafile` row per sample, and processed outputs mirror the shape of the raw
dataset they came from. The rule behind it: *being processable is part of what
defines a sample*, so a sample's own data earns a row. Anything that reduces,
aggregates or transforms **across** that shape — a fitted isotherm over the
plate, a trend across a batch, a figure combining arms — is a `result` with
`derived_from` pointing at the datafiles it consumed. An experiment's output is
therefore usually 1:1 with one batch; subsets and mixtures are legitimate and
keep `sample_ids[]` an array, but the norm is exactly one entry.

Three further notes on shape:

**There is no todo record.** A todo is a planned experiment with no linked
result — a join, not an entity. This matters: a todo table would drift out of
agreement with the plan it came from, and the campaign would then hold two
answers to "what's left". Rendering open work as a query over
`experiment.status` and `result` linkage means it cannot go stale. Placeholders
per hypothesis come from the plan's `proposed_experiments`, each registered as
a `planned` experiment at approval time.

**`verdict?` on a result references, never copies.** The analysis agents stamp
a `verdict_record` (`exp_agents/_replay.py`) and that stays authoritative; the
campaign stores the ID and the one-word outcome.

**The campaign does not own plan content.** It references plan iterations by
number. The reason is recorded in CLAUDE.md under "The transition shim":
`resync_portfolio` exists only because a nested copy of plan directions went
stale and served old data to ~50 readers. A campaign database that mirrors
`plan_history` would reproduce that bug at a larger scale.

## Source of truth: text is authoritative, the index is derived

`campaign.json` (one per campaign, at the campaign root) is the source of
truth: human-readable, hand-editable, diffable, and the thing a person fixes in
a text editor when an agent mis-links a file. A SQLite index is **built from
it** for the visualiser's joins and for `campaign_query`, and is disposable —
delete it and it rebuilds. Not the reverse.

The requirements drive this. "Readily inspectable" and "has to be realistically
human-curatable" both fail against a binary store: nobody repairs a wrong
sample link in SQLite by hand, OneDrive cannot merge it, and `git diff` cannot
show it. The cost is that concurrent writers need a lock — the same lock the
instrument home and skill stores already take (CLAUDE.md, "The provider and the
stores are shared").

**No agent reads `campaign.json` directly.** The campaign reaches an agent only
through tools:

```
campaign_query(select, where)        → rows, not files
campaign_register(kind, fields)      → id
campaign_link(id, to_id, relation)   → confirmation
campaign_open_questions()            → unlinked files, planned-not-run
```

This rule has to hold from the first commit. The context saving this proposal
claims is entirely conditional on it: a 400 KB manifest pasted into a prompt is
the 400 KB ledger with extra steps. The precedent is `query_knowledge_data` —
a directory database is queried, never injected.

## Ingest: the agent links, and asks when it cannot

An ingest agent reads each new file and proposes where it belongs. Filenames
are a signal, not a parser contract: `MMDDYY_Descriptor` is recognised
deterministically where it fits, and everything else — a dropped word, odd
capitalisation, `DyNO33` against `Dy(NO3)3`, a date in the body of a notebook
entry rather than the name — is the model's job, which is what models are
reliably good at. Three outcomes, and the third is the load-bearing one:

- **Confident link** → written, with `source: ingest` and what matched.
- **Plausible link** → written, flagged `needs_review`, surfaced in the UI.
- **No confident link** → the file is registered as a `datafile` with no
  sample or experiment, and lands in an **open questions** tray with the
  agent's question attached ("is `120126_DyNO33_PAA_pH.csv` the pH series for
  `DyNO33_PAA`, or a new sample?").

The file is never left out of the database for want of a link, and a link is
never invented silently. This mirrors `complete_locked_schema`, which aliases
only unambiguous drift and reports the rest as `locked_schema_gap` rather than
a silent NaN — an unresolved link a person can see beats a wrong one nobody
can.

Three rules steel this against the failure modes the real campaign showed.

**1. Look inside the file; the path is the weak signal.** A filename is a
hint a human typed, and the 509 unplaced files of the measured campaign are
mostly what happens when a path is all you have. The data usually declares its
own samples. A `.skax` is a zip whose `Session.xml` carries the plate, 96
`<Well>` elements with `WellLocationX`/`WellLocationY`, and per-well
`ReplicateContent` with a name, sample type, concentration, dilution and
group — a full sample manifest, if you know where to look (and know to resolve
the `z:Ref` back-references, or half of it reads as empty). A delimited table
usually names its wells or samples in a header. **So content evidence
auto-links and filename evidence only ever proposes**, flagged
`needs_review`: those are different strengths and the schema should not record
them as the same thing.

**2. A large miss is one question, not a hundred.** Queueing 509 individual
questions is the same as losing the files. When the unresolved share of an
ingest crosses a threshold, the run **stops and asks once**, with the pattern
it saw rather than the files it failed on: "none of these 500 files under
`analysis/results/` has a sample I can find — are these agent outputs that
should link through their run record?" The partial work is not applied. A
small miss stays per-file, where a per-file question is answerable.

**3. An unknown format is a request for the instrument's file schema.** When
no reader can open a suffix, the agent asks for one — once per format, not
once per file — and says what it needs: where the sample identity, the well
or channel index, and the acquisition time live in that file. This is the
seam to the instrument-schema work happening outside this project: the
campaign already carries `experiment.instrument` and `datafile.kind`, so what
comes back has somewhere to live, and a reader registered for a suffix turns
every later file of that format into content evidence. Readers are therefore
**pluggable by design** — the same drop-in seam the data-processing goal asks
for, and the reason the format knowledge lives in a reader rather than in the
ingest prompt.

The notebook `.txt` is an ingest source in its own right, not just an
attachment: it is the human's event log, and parsing it loosely (proposed
entries, human-confirmed) is how experiments that nobody told the system about
enter the database. It is never itself a sample — the measured check turned
`101426_Phosphate_Campaign_Notebook.txt` into a specimen called "Phosphate",
so narrative files are classified out before any name parsing runs.

## Identity: campaign IDs are typed, sample IDs are issued

These are two different problems and conflating them is how the scheme becomes
unusable.

**The campaign ID is human-transcribable**, because its job is to be written in
a paper notebook and said out loud: `CdSeNPs_ElectrodeFabrication_122526`. It
lives in `session_meta.json`, not in the directory name — `deliverables.json`
stores **absolute** paths (20 of them here), so renaming campaign directories
breaks the existing ledger for no benefit the metadata field doesn't give.

**Sample IDs are issued by the system, not propagated by the human.** Nobody
carries a hundred unique IDs by hand, and a scheme that assumes it will be
ignored on the first busy day. Two paths:

- **Plan A — issued at the source.** Where the equipment is driven by SciLink
  (an Opentrons protocol, an MCP instrument, generated code), IDs are minted
  when the samples are defined and written into the protocol and its outputs.
- **Plan B — resolved at ingest.** A human arrives with "the Nd PAA plate" or a
  file named for a tray position. The ingest agent matches it to issued IDs
  where it can, and where the input is too generic it **mints** IDs and records
  the loose human label as `sample.label`. The human keeps referring to things
  their own way; the database keeps identity.

So `sample.label` is the human's name and is not required to be unique;
`sample.id` is the system's and is.

**The batch is what a plan mints.** An approved plan rarely knows its
individual samples — it knows "24 wells, Nd/PAA, pH 3 to 9". So approval mints
a **batch** ID (with `planned_count`), and sample IDs are minted when the
samples are actually made or first ingested. This is why the batch needs a row
of its own: at plan time it is the only sample-side thing that exists. A plan
that is never executed leaves a `planned` batch, which an `abandoned` tag
retires — a bookkeeping state, not a collision risk, since nothing was minted
per sample.

**ID format: 8 characters, uniqueness checked at mint.** Short enough to read
off a vial and type into a notebook, large enough that a campaign will never
exhaust it. One implementation note: draw from an alphabet that excludes
visually ambiguous characters — Crockford base32 (no `I`, `L`, `O`, `U`) is the
usual choice, giving 32⁸ ≈ 1.1 × 10¹² and removing the `0`/`O` and `1`/`l`
transcription errors that matter precisely because these IDs get hand-copied.
Minting checks the campaign for an existing ID and redraws, so collision is not
a probabilistic argument at all.

## File layout

Additive. Existing agent subfolders keep working; the campaign root gains four
things.

```
<campaign>/
  campaign.json          # source of truth
  campaign.sqlite        # derived index, disposable, gitignored
  notebook.md            # the narrative a person WRITES
  notebook/              # ingest inbox — codified, watched
  outputs/               # the only place a person needs to look
  analysis/ planning/ uploads/   # unchanged
```

`notebook/` becomes a real convention rather than one user's folder: watched,
ingested, and the documented answer to "where do I put the data I just took".

`notebook.md` is the other half of the word and is deliberately NOT inside it:
the folder is an inbox of files the instruments wrote, the file is prose the
person wrote. Putting the narrative inside the inbox would make ingest read
the lab notebook as a data file and register it as one. `notebook_view`
returns both, named apart.

`outputs/` holds **copies**, not symlinks — OneDrive and Windows make symlinks
a support burden, and this tree is already on OneDrive. The manifest records
provenance back to the originating run directory, so a copy is never orphaned.
Run directories keep their `_scratch` / `_tmp` convention and stay as the
audit trail; nothing is deleted.

## What this does for context budget

The current shape is not that workers are overloaded — it is that the
*orchestrator* carries everything and the workers' results are never distilled.
Worth stating because it narrows the work:

- **The lean tool-focused worker already exists.** `run_derivation` is handed
  `sources`, `task`, `code`, an executor and an output directory
  (`analysis_orchestrator_tools.py:2230`) — no chat history, no orchestrator
  messages. Data processing is already shaped the way it should be.
- **The orchestrator's history is managed bluntly.** Tool results over 30 KB
  are truncated to 5 KB once the total passes 100 K chars
  (`planning_orchestrator.py:1748`). That is a length cap, not a summary:
  `chat_history.json` here is 753 KB.
- **The ledger is where the waste is**, per the table above.

The campaign layer addresses the third directly. **Corrected at stage 4,
where this was measured and built:** the saving is in the PROMPT, not on
disk, and `files_produced` keeps its paths. Replacing them with ids was the
original plan and is wrong — some thirty readers take those paths (the
fan-out's figure panel picks images out of the list by suffix, telemetry
counts them, the UI links them), and an id is not a path. So the ledger entry
still carries every path, and what shortens is the delegation summary the
meta LLM reads: the dozen most readable files, the total count, the campaign
row ids, and one sentence telling the model to ask `campaign_find` for the
rest.

Measured over the campaign's own 20 delegations (664 paths, 137,868 bytes of
`files_produced` in a 407 KB checkpoint — a third of the ledger): the
LLM-facing file block goes **137,868 → 41,702 bytes**, 11 of the 20
delegations pruned, the largest single block 48,574 bytes before. The
remaining 42 KB is mostly the ids themselves, counted here at the worst case
of one per file.

It also makes summarise-and-prune *safe*, which is the real prize — a
recontextualising summary can cite `result:...` IDs instead of restating
findings, because the detail is retrievable by query. Today a pruned summary
loses information permanently, which is why nobody prunes.

Replacing the truncation with a real summarise-and-prune is a separate change
and should not be bundled here; it becomes worth doing once the database exists
to hold what the summary points at.

## Where it lives

```
scilink/campaign/          # schema, store, index, linker — no chat/orchestrator imports
scilink/campaign/views.py  # what a surface SHOWS: pure dicts, read by both
scilink/cli/campaign.py    # scilink campaign show / questions / browse / notebook / ...
scilink/server/campaign_api.py
webui/src/components/CampaignPanel.tsx
webui/src/components/NotebookPanel.tsx
```

`views.py` is the rule that keeps the two surfaces from diverging: neither
the CLI nor the API computes what it shows, so a view that is wrong is wrong
in both places at once and is fixed once. Adding a panel in stage 6 means
adding a view here, not reading `campaign.json` from React.

`scilink/campaign/` stays free of session, chat and orchestrator imports, for
the reason `scilink/live/` does: the campaign outlives any one session and
should be readable without constructing an agent. `scilink campaign` follows
`scilink instrument` / `kb` / `memory` as a CLI noun.

Two conventions this must respect:

- **Words live in Python.** "Campaign" and every status label go in
  `scilink/ui/vocabulary.py` and are exported to `webui/src/vocabulary.ts` by
  `scripts/gen_vocabulary.py`; `npm run check:vocabulary` enforces parity.
  Editing the `.ts` file directly fails the check.
- **A new human-feedback gate declares a `subject`**, never a console parser
  (CLAUDE.md, "A human-feedback gate declares what is under review"). The
  ingest clarification question is such a gate: it gets a subject built from
  the candidate links, with the `fields` and `candidates` blocks.

## Build order

Backend first, per CLAUDE.md "Sequencing — hard features first, UI later".
Each stage is independently useful and testable headless.

1. **Schema, store, derived index.** `campaign.json` read/write under a lock,
   ID minting, SQLite projection, `scilink campaign init/show/query`.
   **Converting existing sessions is explicitly not a goal** — the campaign
   above is used to check the schema holds against real shapes and volumes,
   not as a migration target. A backfill reader may appear later as a
   convenience; nothing should be designed around it.
2. **Linking and ingest.** Pluggable content readers, classification, the
   filename recogniser, the evidence ladder, the blocked-ask rule, the
   per-format schema request, and the `needs_review` / open-questions trays.
   Done; measured above. The LLM adjudicator attaches at `ingest.scan`'s
   `adjudicator` seam, and `notebook/` is an inbox a person or the CLI feeds
   rather than a watched directory — watching it is a daemon question, not a
   schema one.
3. **Agent surface.** Five tools — `campaign_overview`, `campaign_find`,
   `campaign_register`, `campaign_link`, `campaign_revise` — registered on all
   four orchestrators (the three modes and the meta) through the
   `_register_tool` seam `session_events.register_history_tools` already uses;
   `record_deliverable` extended with `kind`, `sample_ids`, `experiment_id`,
   `derived_from`; the agents' own run records adopted as results. Done;
   measured below. The open-questions tray is read through `campaign_overview`
   and queried through `campaign_find` rather than being a tool of its own —
   a count plus one SELECT, where a sixth tool would have been a fixed view.
   `files_produced` → IDs and plan-approval registration were left to stage
   4, where both landed — the first in a different form than planned, for the
   reason recorded under "What this does for context budget".
4. **Automatic adoption, planned rows, and a shorter prompt.** Done; measured
   below.

   The item this stage originally held — "fix the derivation directory name,
   it stacks a `derive_` prefix per link" — **was already fixed on `main`**
   before this proposal was written (`_derive_source_name`, #830 / f915f9c5,
   2026-11-17). The observation came from the measured campaign's folder
   names, not from the code: its stacked folders were written by runs on an
   older installed copy, the newest on 2026-12-02. Nothing was changed here,
   and the stale line is left recorded rather than quietly deleted — reading
   a defect off artifacts instead of the source is the mistake worth
   remembering.

   What stage 4 does instead:
   - **Adoption happens on its own.** `run_task` registers its new run
     records in the session's campaign and returns their ids as
     `campaign_records`. `scilink campaign adopt` stays for a session that
     predates the campaign.
   - **An approved plan leaves rows with nothing run yet**
     (`_stamp_human_review` → `campaign/plans.py`), keyed on (title,
     iteration) so a refined plan adds only what it introduced. Experiments
     only: a plan on paper does not yet know which samples were prepared
     together, and minting a batch would record provenance nobody observed.
   - **The delegation summary cites ids instead of paths** (see "What this
     does for context budget", corrected there).
5. **CLI and vocabulary.** `scilink campaign` fleshed out; session→campaign
   wording through `vocabulary.py` with the old prefixes as legacy.

   The web UI is the primary surface, so the CLI is built so that it CANNOT
   be the one that decides what a surface shows:
   - **`campaign/views.py` is the content, and both surfaces read it.** Pure
     functions from a campaign to a JSON-able dict — `status_view`,
     `questions_view`, `browse_view`, `record_view`, `notebook_view`,
     `tables_view`. `scilink campaign show` prints `status_view`; stage 6's
     endpoint returns it. `--json` on every read command prints it verbatim,
     which is also how the two are kept honest: a test asserts the printed
     JSON equals the view the module returns.
   - **The status view is a state view, not a table browser.** It answers
     where the campaign stands — counts, progress by status, the three
     question trays, the newest results, the notebook, the two folders — and
     carries no record bodies, so it does not grow with the campaign
     (measured: 6.2 KB against a 407 KB document). The schema browser is the
     separate, secondary thing.
   - **A session directory IS a campaign** (`store.ensure_campaign`, called
     from the shell, the web session manager and the Streamlit sidebar as
     the directory is made). Without this the wording would be a promise
     about nothing: a Campaign tab over a session with no `campaign.json`.
     It is idempotent, never raises, and mints its id from the folder name
     (`ids.as_campaign_id`).
   - **The prefix rename keeps every old session resumable.**
     `<mode>_session` → `<mode>_campaign`, with the old spelling in
     `legacy_prefixes`. Discovery already globbed every prefix
     (`sessions.discover_resumable`); the three Streamlit sites that globbed
     one now share `config.session_dir_candidates`, and
     `session_meta.timestamp_label` reads the stamp off the END of the name
     — removing a canonical prefix from a legacy name used to slice the
     label out of the middle of the folder name.
   - **The words are in the vocabulary** (`vocabulary.CAMPAIGN`: record-kind
     names and one-line blurbs, statuses, the three trays, the notebook and
     folder words, the query box), exported to `webui/src/vocabulary.ts` by
     `scripts/gen_vocabulary.py`. A view returns ids and kinds, never a
     label. Tests hold the vocabulary to the schema: every record kind has
     words, every status the schema allows has a label, and the trays are
     exactly `open_questions`' keys.
   - **The notebook is a file a person writes** (`notebook.md`, beside the
     document), distinct from `notebook/`, which is the ingest INBOX. Both
     are returned by `notebook_view` together, named apart, because one word
     covers two things. Writes are atomic through the document's own rename,
     `append` exists so adding today's entry does not resend the week, and
     the only refusal is on size.
6. **API and the web UI.** Status view first, then the notebook
   editor, then the schema browser. The notebook panel comes before the browser
   because it is the only one of the three that lets a person *write* to the
   campaign, which is what closes the ingest loop. The content was already
   decided — stage 6 is endpoints over `views.py` plus the React panels, not
   new reasoning about what to show. Done; measured below.

   - **The endpoint returns the view, unchanged.** `campaign_api.py` is one
     function per route, each resolving the session's campaign and calling one
     view. Tests compare HTTP bodies to the view functions field for field, so
     a second answer cannot grow here.
   - **What the API adds is only what a view cannot have**: which campaign
     (`find_campaign` from the session directory up), the writes the trays need
     to be trays (`link`, `revise`, the notebook, ingest), and one error type
     (`CampaignApiError(status, message)`) so the routes stay as thin as the
     memory panel's.
   - **A session with no campaign is answered, not failed.** `GET .../campaign`
     is the one read that returns `has_campaign: false` with the offer to
     create one; every other route 404s. Without this the tab would look broken
     on every session made before the layer.
   - **The notebook is the person's, and the guard is shared.**
     `campaign/guard.py` holds one deny list (`campaign.json`, `notebook.md`)
     consulted by `save_file` / `append_file` / `edit_file` / `rename_file` in
     analyze, simulate AND plan — the asymmetry stage 5 named is closed. The
     editor appends by default, so a tab left open since morning cannot
     overwrite an afternoon somebody else wrote.
   - **The panel reads the vocabulary for every word it shows**, including
     singular/plural per record kind — a count that renders "1 batches" is the
     kind of thing only a browser shows you.

## What the schema check against the real campaign showed

Stage 1 was checked by building an equivalent campaign from
`meta_session_20261012_151701` — read-only, as a shape and volume check, not a
migration. Results, because two of them change what the ingest agent has to do.

**Volume is a non-issue.** 17 batches, 22 samples, 17 experiments, 531
datafiles and 20 results come to a **179 KB** `campaign.json`, written in
**0.53 s**; the SQLite projection is 180 KB, builds in **0.01 s** and answers a
three-table group-by in under a millisecond once cached. Nothing here needs a
server, and the one-document decision (settled item 1) costs nothing at this
scale. `tests/test_campaign_store.py` pins those shapes.

**The filename convention parses 22 of 27 notebook files, and the 5 it refuses
are all correct refusals.** `ConditionsBackup.txt`, `skax_lib.py`,
`saturation_screening_v2.py`, `saturation_screening_v3.py` and
`whole_plate_turbidity_control.skax` are scripts, a backup and an undated
control — none is a sample. So the ingest agent's first job is not fuzzy
matching, it is **classification**: *is this a sample's data at all?* A
deterministic parser cannot answer that, which is the argument for the agent
doing it.

**Two parser traps the agent has to avoid**, both found this way:

1. `101426_Phosphate_Campaign_Notebook.txt` matches `MMDDYY_Descriptor` and
   became a sample called "Phosphate". The notebook narrative is an ingest
   *source* and must be excluded from sample parsing by construction, not by
   a name heuristic.
2. `102226_DyNO33_NaDBP` and `102226_DyNO33_NaH2PO4` collapsed into one batch,
   because what follows the second underscore is not a replicate qualifier —
   it is the **condition**, and these are two different experiments. Taking
   the first token as the descriptor silently merged them. A human reading the
   two names would never confuse them, which is exactly the judgement the
   agent is for.

**Most files start unplaced, and that is the honest state.** 509 of 531
datafiles had no sample inferable from their path, because they are agent
outputs under `analysis/results/<run>/`. They are registered and queued rather
than dropped, which is the design working — but it means the open-questions
tray is the main surface on day one, and that linking agent outputs back to
samples must come from the run's own record (`analysis_results`), not from
paths.

## What ingest did to the real notebook folder

Stage 2 run over the same campaign's `uploads/Notebook/` (27 files), to be
compared with the 509-of-531 unplaced that the path-only check produced:

```
27 files   21 data   2 narrative   3 script   1 note
21  linked from the file's contents          0 proposed from a filename
 0  no sample found                          0 open questions
→ 21 batches, 1091 samples, 21 experiments, 27 datafiles
  scan 0.07 s, apply 1.09 s, campaign.json 292 KB; a second run skips all 27
```

**Reading inside the file is the whole difference.** Every data file linked on
content; none had to fall back to its name. `whole_plate_turbidity_control.skax`
— one of the five files the filename convention refused — came back with 96
wells, because the file says what it holds even though its name does not. The
plates carry 52, 56 or 96 loaded wells, and the 40 empty wells of a part-loaded
96-well plate are reported and marked rather than minted as phantom samples.

**Two silent-merge bugs this found, both now structural.** Each is the same
mistake in a different field: trusting a name an *instrument* generated as
though a person had chosen it.

1. **All 21 exports call their plate "Plate 1."** Taking the container name as
   the batch label merged twenty plates into one batch. The batch is the run —
   its date and descriptor — and the container is kept as a description.
2. **SkanIt names every unknown `Un0001`, `Un0002`, …** per plate, so naming
   samples after the instrument's label collapsed a plate into one sample. The
   well position is the identity when the labels are instrument defaults (the
   reader says when they are); a name a person actually chose wins over the
   position.

**A tray that nags is a tray nobody reads.** Scripts, notes and the campaign's
own notebook are recorded as datafiles but are *settled* by their
classification — they legitimately have no sample, so they never appear as open
questions. Only a `raw`/`processed`/`figure`/`intermediate` file with no sample
is a question (`schema.SAMPLE_BEARING_KINDS`).

Still unmeasured at stage 2: the 509 agent outputs under `analysis/results/`.
They are what the blocked-ask rule exists for, and linking them wants the
run's own record rather than a reader — the next section.

## What adoption did to the agents' own outputs

Stage 3 run over the same campaign, after ingest, from
`analysis/checkpoint.json` (`scilink campaign adopt --session <root> --apply`):

```
29 run records → 15 adopted, 74 results written, 14 failed runs skipped
   57 of 74 carry lineage   33 carry samples   21 capped to derived_from
   4 inputs named as not in the campaign      0 open questions
   1.3 s, campaign.json 382 KB; a second run writes nothing (74 skipped)
```

**The run record is the link a path cannot give.** A product's path
(`analysis/results/derive_.../slopes.csv`) names no sample, but the run that
wrote it declares the plate exports it read, and ingest has already split
those into wells. So the samples come down the lineage: resolve each declared
input to the row it already is, inherit its samples and its experiment, and
the output is placed without guessing. A chain resolves two ways — the
parent's `analysis_id`, and the parent's output directory given as a source —
and both land on the same row.

**74 of 641, not 641 of 641, and that is the point.** The results tree holds
641 files; 74 are declared products. The rest are unpacked archive members,
scripts, logs and the re-saves of 14 failed attempts. A run says what it
meant to produce, so that declaration — not a walk of the directory — is what
the campaign indexes. This is the "the human only needs to see the final
result" requirement made structural rather than filtered later.

**Three judgements, each visible rather than silent.** A failed run (or one
its own verifier rejected) is counted and skipped, not recorded as a result —
`--include-failed` takes them when someone wants them. An input the campaign
does not know is listed by path instead of guessed at, and its product is
still recorded, link-less. And past 96 samples behind one result the sample
link is dropped with the reason on the row: `derived_from` still reaches the
samples one hop further out, and a thousand ids on one row is a denormalisation
nobody asked for. 21 of the 74 hit that cap, all of them multi-plate
aggregations.

**What `verdict` means here.** It is the run's own verifier's word, copied
verbatim. Nothing in the campaign layer judges an analysis; the layer records
who said what, which is also why `script` is on the row — a number a reviewer
doubts leads back to the file and then to the code that wrote it.

## What stage 4 did on a mirror of the real session

The stage-3 numbers came from pointing the CLI at a session from outside it.
Stage 4's hooks resolve the campaign by walking UP from the caller's own
directory, so they were run on a faithful mirror of the layout — the campaign
at the session root, the inbox and the 29 run records real, the 74 products as
empty stubs at their own paths (adoption reads records, never product bytes):

```
adopt_into_session(<session>/analysis, records)
  -> 15 runs, 74 results, 74 ids, 0.3 s
register_planned(<session>/planning, plan_experiments(current_plan), iteration=2)
  -> 1 planned row
  21 batches  1091 samples  22 experiments  27 datafiles  74 results
  open questions: 1 planned, 0 unplaced, 0 needs_review
```

**Paths are relative now, and that is the difference the layout makes.** Run
from outside, every product path stayed absolute; with the campaign at the
session root they are `analysis/results/<run>/<file>` — the form that
survives the folder being moved or synced, which is what a campaign on
OneDrive needs.

**The one planned row is the feature working and the gap showing.** The
campaign's real plan (iteration 2, approved 2026-10-15) carries one
experiment with a hypothesis, and it lands as the single open question:
*Nd(III)-DBP Plate 1 … | iteration 2*. It is also not linked to any of the
21 `done` experiments ingest built from the data — and that plan WAS
executed. Nothing in this stage closes that: a planned row and the runs that
answered it are connected by `campaign_link`, by a person or by an agent that
proposes the match. Proposing it is a model's judgement about whether a
measurement answers a hypothesis, which is a reasonable next step and not a
deterministic one, so it is not smuggled in here.

## What stage 5 measured

The views were run against a copy of the real campaign — 21 batches, 1,091
samples, 23 experiments (21 `done` from ingest, 2 `planned` from an approved
plan), 28 data files, 74 results adopted from the session's own run records.

**The status view does not grow with the campaign.** 6.2 KB of JSON against
a 407 KB document, and it holds no record bodies except the eight-row recent
strip — a test asserts that, because the first thing a status endpoint does
when it is written carelessly is return the tables. `questions` is 927 bytes
and `tables` 1.4 KB. The browser is where the rows live, one page at a time,
with its own `total`.

**The trays each had something real in them.** One unplaced raw file, two
planned experiments with their hypotheses, and — the honest result — zero
`needs_review`: adoption writes a `review_note` ("104 samples behind this
result; the link is left to `derived_from`") WITHOUT setting `needs_review`,
because that is a stated caveat, not a question for a person. The tray is
not nagging about 74 results, which is what would have happened had the two
fields been one.

**Lineage reads in both directions.** `record_view` on a real figure lists
the two `.skax` files it came from and, on the file it was derived into, the
table that cites it. Reading DOWN (what was made from this) is the direction
a person asks in and is not a stored field; it is a scan of `derived_from`.

**What the rename cost, checked rather than assumed.** Four prefixes moved to
`<mode>_campaign` with the old spellings kept as legacy. Nothing in the
repository hardcodes a prefix outside the vocabulary; the thirteen
occurrences are all in tests, all under the OLD spelling, and all still pass
— which is the back-compat path being exercised rather than asserted. Two
real defects the rename exposed were fixed, not worked around: three
Streamlit surfaces globbed a single prefix (they now share
`config.session_dir_candidates`), and `timestamp_label` stripped a prefix it
was handed, so a legacy-named session shown by a current-prefix caller
rendered its label out of the middle of the folder name.

## What driving the panel showed

Stage 6 was driven in a browser against the same copied campaign (21 batches,
1,091 samples, 23 experiments, 28 data files, 74 results), served by the real
`create_app` with a session injected — status, the three trays, the records
browser, a record's lineage, the notebook, a SQL join, and the full ingest
loop. Everything below was found by driving it and would not have been found
by a test, which is the argument for building the panel before the next
backend stage of anything.

**Three defects were browser-only.** (1) After an apply, the ingest notice
still offered "write these records" — the notice became `{text, offer}` so
the button is a property of the answer rather than of the view being open.
(2) Plurals were wrong at one: "Wrote 1 batches". The vocabulary already
carried `one` and `many` per kind and the panel was not reading them; it now
does (`counted()`), and the same message reads "Wrote 1 batch, 2 samples, 1
experiment, 1 data file." (3) The apply message and the preview's counts
could disagree silently when ingest skipped an already-registered path, so
the skipped count is now said: "Nothing new — 2 already registered."

**A write was confirmed outside the surface that made it.** Placing the
unplaced raw file onto sample A1 moved the tray 1 → 0 and the badge
"Waiting (3)" → "(2)", and `scilink campaign get` on the record showed the
link on disk. A panel that only agrees with itself proves nothing.

**The half-edited document is a normal state, and it surfaced as a 500
first.** `open_campaign` does not parse, so a truncated `campaign.json` threw
from inside whichever view asked. Reading the document in `_campaign()`
instead makes it one 409 that names the `.bak` — the file is hand-editable by
design, so this is a state the surface must have words for.

**The guard needed a behavioural test, not only a source scan.** The stage-6
test scans all three orchestrator tool files and counts guard calls against
write tools, which catches a NEW tool added without one; it cannot catch a
broken refusal. `tests/test_file_tools_per_mode.py` now calls all four
writers with `notebook.md` on all three modes' real tool objects and asserts
the decline, that an ordinary `my_notebook.md` still writes (the guard matches
two names, not a pattern), and that copying the notebook OUT is allowed —
reading it under another name is not writing it.

## What the first driven session asked for

Six changes after a person used the panel on their own campaign
(2026-12-05). Three are a word and two columns; three are load-bearing and
are recorded here because each settles a rule rather than a pixel.

**Ids carry a kind letter, and optionally the label.** A batch id starts
with ``B`` and a sample id with ``S`` — the two kinds a person writes on a
plate, a vial and a glove, so a sample id pasted into a batch field looks
wrong immediately. The other three stay unmarked rather than spending a
character on a distinction nobody transcribes. Both letters are in the
alphabet, so a prefixed id is an ORDINARY record id: nothing validates
differently and every id minted before this stays valid.

``id_style`` on the document chooses how the rest is drawn — ``random`` (the
original) or ``reflect``, which spends up to four characters on the record's
own label (``A1`` -> ``SA1…``, ``Plate 12`` -> ``BP1AT…``). It is a property
of the CAMPAIGN, not of the caller that happens to add a record, because
ids that change shape halfway through a campaign are worse than either
choice. ``reflect`` trades randomness for legibility — three random
characters per stem, not eight — so minting walks progressively shorter
stems and ends at a pure random draw; uniqueness stays CHECKED against the
campaign, never argued. A label that folds to nothing (an em dash, an
emoji) falls back to a random tail for that record alone. The fold is
Crockford's, so ``L`` becomes ``1`` and ``O`` becomes ``0``: ``well-H12``
reads as ``WE11``, which is the hand-copy safety the alphabet is for.

**A column a kind does not have is not shown.** ``kind`` is declared on a
datafile and a result only, so the browser's fixed five columns left it
empty under batches and samples — which reads as missing data rather than as
a field that does not exist, and was reported as exactly that ("probably an
artifact of this being an adopted session"). It was neither: the ingest
agent cannot set ``kind`` on a batch, and the store would refuse the record
if it tried. ``views.display_columns`` now decides per kind — the
classifying column is ``status`` for the three kinds with a lifecycle and
``kind`` for the two with a type — because which fields exist is a schema
fact and belongs in the view, not in a surface. ``created`` joined the set
for every kind.

**A record shows its file, through the Files tab's own preview.** A result
that is a figure, a table, a report or a script is shown in the record page
rather than left as a path to go and find. Two decisions:

- **One preview stack.** ``FilePreview``'s dispatcher is exported and
  reused, so images, csv/tsv/xlsx, markdown, json, code, npy arrays and
  structures all render here exactly as they do under Files, and a format
  added to one is added to both. SVG was missing from the image list and is
  now in it (drawn through ``<img>``, which does not execute script inside
  an SVG — the inline, ``<object>`` and ``<iframe>`` routes do and are not
  used).
- **One path fence.** ``campaign/record/{id}/file`` returns METADATA only;
  the bytes come from the session's existing ``/files`` route through the
  session-relative ``rel``. The endpoint is keyed on a RECORD ID, never on a
  path the caller names, so the only reachable files are the ones the
  document already registers, inside the session. A registered path outside
  it — which is normal for an adopted campaign, and is what a hand-edited
  document could name — is reported with its path and is not served. The
  view returns facts (there or not, how big, fetchable or not) and no
  "this is an image" field: a second classifier beside the frontend's
  extension dispatcher is the duplication ``views.py`` exists to prevent.

Found only by driving it, each now fixed: a relative path in a record
resolved against the process CWD rather than the campaign (it would have
pointed anywhere a server was started from); a ``table-layout: fixed`` rule
for the browse table also hit a previewed CSV and squeezed its 43 columns
into slivers; and "Back" returned to the first page instead of the page it
was opened from, which is the one thing a button called Back must not do.
The view labels ("Status", "Records", "Waiting") were spelled in the
``.tsx`` while the notebook's and query's came from the vocabulary — which
is how a rename reaches one surface and not the other, so all five now live
in ``vocabulary.CAMPAIGN["views"]`` and a test asserts the panel holds none
of its own.

## The UI: status before schema

The headline view is **not** a database browser. A table browser answers
"what's in the database"; the stated problem is that *progress gets lost or
forgotten*, which needs a state view:

- what is planned, running, done, abandoned — per experiment, against its
  hypothesis
- what is unlinked or `needs_review` and waiting on a person
- what has data but no analysis, and what has analysis nobody has looked at
- the campaign ID, large, because people need to transcribe it

The samples/experiments/data/results browser is the second tab, and the lineage
graph the third. Figures are shown from existing `datafile` rows of
`kind: figure` keyed to their sample and experiment — the PNGs are already
written, and surfacing them costs nothing.

**The notebook is editable in the UI.** As built: a panel over `notebook.md`
(the narrative beside the document, distinct from the `notebook/` inbox),
saved through `PUT .../campaign/notebook` — its own route rather than the
session file routes, because those same four tools are exactly what the guard
refuses. It lists the notebook FILES ingest has read beside the text, named
apart. Two reasons it is worth building rather than leaving to a text editor:
the notebook is an *ingest source*, so a person writing "repeated the Dy run
at pH 5, plate 2" wants to see what that did to the database, and
round-tripping through an external editor on a OneDrive path is exactly where
edits get lost. Plain text stays the format — no rich text, no structured
form; the parser tolerates prose and the human keeps writing prose. Appending
is the default and sends only the new text, so a stale tab cannot overwrite an
entry somebody else added; replacing the whole file is explicit and says so.

## Deferred and declined

- **Matplotlib / live plotting in the UI.** Deferred. Runs already emit
  figures; showing existing ones keyed to sample and experiment delivers most
  of the value at a fraction of the cost. Revisit once the schema is stable.
- **A pipeline / DAG engine for data processing.** Declined. The flexible
  drop-in story is served by "a processing step is a script plus a declared
  input/output contract, registered as a `result` with `derived_from`" — the
  per-run `scripts/` directories already hold the scripts. A DAG engine is a
  large dependency that the reliability ladder (prose → code-in-markdown →
  `TOOL_SPEC`) already covers from the other direction.
- **SQLite as source of truth.** Declined above: not hand-curatable, not
  diffable, not mergeable on OneDrive.
- **A todo table.** Declined above: derivable, and a copy would drift.
- **Renaming campaign directories to the human ID.** Declined: breaks the
  absolute paths in `deliverables.json` for no gain over a metadata field.
- **Replacing the delegation ledger.** Not in scope. It shrinks as a
  consequence of stage 3; removing it is a separate decision.
- **A shared deny-list for `campaign.json` across the file tools.** Done in
  stage 6, which is where it was needed: `campaign/guard.py` holds the list
  and the reasons, and all three orchestrators' write tools consult it. The
  planning seam (`_state_backed_refusal`, which also refuses
  `checkpoint.json`) delegates to it rather than carrying its own message —
  two copies of a rule is how the notebook ends up writable in one mode. The
  reasons differ per file and both are in the guard: the document is
  hand-editable by a *person in an editor* while a text tool would write it
  without the lock and without validation; the notebook is the person's
  record. The `checkpoint.json` asymmetry is untouched and still pre-existing
  — it is state the planner owns, not a campaign file.
- **A notebook tool on the agent surface.** Declined, on the user's ruling
  (2026-12-05): "the agent has access to all manner of metadata and the file
  system, it doesn't need a notebook, that is for the human." The five
  campaign tools read and write RECORDS; `notebook.md` is the one artifact in
  the campaign whose author is the person. A note nobody wrote cannot be told
  from one they did, and the file is an ingest source, so a synthesised entry
  would come back as records. The agents' half of this is reading: ingest
  reads the notebook FILES, and `notebook_view` returns the narrative to
  anything that asks. There is no agent write path — the guard enforces that
  rather than the convention asking for it.
- **Rewriting the Streamlit resume surface.** Declined. The prefix rename
  exposed two real defects there and both were repaired at their own altitude
  — one shared discovery helper (`config.session_dir_candidates`) and a
  `timestamp_label` that reads the stamp off the end of the name. The
  surface itself is legacy and is not where stage 6 goes.
- **Changing the session-directory layout.** Declined. Only the PREFIX moved;
  a campaign is still the session directory, with `campaign.json` beside
  `checkpoint.json`. Giving the campaign a directory of its own would fork
  every absolute path the agents have already written.

## Settled

Decided 2026-12-04; recorded so these are not relitigated mid-build.

1. **One `campaign.json`.** Not a file per record type. Simpler to reason
   about and to lock; revisit only if a measured campaign makes it hurt.
2. **One campaign per session, and other campaigns are read-only.** A session
   holds exactly one campaign. Cross-campaign queries are supported and
   valuable — "has anyone run Dy at pH 5" — but a session may only *write* to
   its own: the lock protects a campaign from concurrent agents, and nothing
   should let an analysis in one campaign mutate another's records. Read-only
   cross-campaign access is a store-level concern, which is another reason
   `scilink/campaign/` must be constructible without a session.
3. **`abandoned` is a tag, and there is no ID-exhaustion problem.** Since
   per-sample IDs are minted when samples exist and a plan mints only a batch,
   an unexecuted plan leaves one `planned` batch to retire, not a drift of
   orphan samples. `abandoned` is bookkeeping.
4. **The agent lock is sufficient; multi-user is out of scope.** Two people in
   one campaign on a shared lab server is explicitly not handled here, rather
   than half-handled.

5. **Open work is keyed to experiments.** Batches are temporal/spatial
   provenance, not the unit of progress; an experiment's `sample_ids[]` says
   which part of which batches it touched, so `batch_ids[]` is dropped as
   derivable.
6. **Ingest splits per sample.** Processed outputs mirror the shape of the raw
   dataset; reductions and meta-transformations across that shape are
   `result` records, not datafiles.

## Open questions

1. **Does a `planned` sample exist before its batch is prepared?** Stage 1
   allows it (status is on the row) but nothing mints one, since plans mint
   batches. The case that would need it is a plan naming specific named
   samples rather than a grid — worth leaving unbuilt until one appears.
2. **Where does `campaign.sqlite` live for a read-only campaign?** Writing the
   index beside a campaign the session may not write to contradicts rule 2
   above; the likely answer is a per-session cache directory keyed by campaign
   path, decided when cross-campaign queries get built in stage 3.
