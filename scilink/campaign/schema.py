"""What a campaign holds: six record kinds and one lineage edge.

This is an index over the filesystem, not a LIMS. The shapes are declared here
once, so the store, the SQLite projection and the agent-facing tools all agree
on what a row is.

    campaign     what the work is about
    batch        samples linked temporally and/or spatially — the provenance
                 that cannot be reconstructed later (same plate, same prep,
                 same day). Minted at plan approval, when no sample exists yet.
    sample       one processable thing. ``label`` is the human's name and need
                 not be unique; ``id`` is the system's and is.
    experiment   the semantic unit, deliberately broad: an analysis, a
                 treatment, an instrument run. ``sample_ids`` says which part
                 of which batches it touched, so no batch link is stored —
                 it is derivable through the sample.
    datafile     one sample's data. A multi-sample acquisition is SPLIT at
                 ingest, and processed outputs mirror the shape of the raw
                 dataset. ``sample_ids`` is an array because mixtures are
                 legitimate, but the norm is exactly one entry.
    result       anything that reduces, aggregates or transforms ACROSS that
                 shape: a fit over a plate, a trend across a batch, a figure
                 combining arms. ``derived_from`` names what it consumed and
                 ``script`` the code that produced it, so a number a reviewer
                 doubts leads back to the file and the code behind it.

Validation is permissive by design. A record may be incomplete — an ingest
that could not place a file writes a datafile with no sample, and that is a
question for a person, not an error (see ``needs_review``). What is refused is
a record that would corrupt the index: an unknown kind, a malformed id, a
dangling reference, a field of the wrong type.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from . import ids

# ── Record kinds ──────────────────────────────────────────────────────────

BATCH = "batch"
SAMPLE = "sample"
EXPERIMENT = "experiment"
DATAFILE = "datafile"
RESULT = "result"

#: Record kinds in dependency order — a kind only ever references kinds
#: before it, which is also the order a reader can load them in.
KINDS: Tuple[str, ...] = (BATCH, SAMPLE, EXPERIMENT, DATAFILE, RESULT)

#: Plural form used as the key in ``campaign.json`` and as the SQLite table
#: name. Spelled out rather than derived: ``batch`` + ``s`` is "batchs", and a
#: person reads these names in a query.
TABLE = {BATCH: "batches", SAMPLE: "samples", EXPERIMENT: "experiments",
         DATAFILE: "datafiles", RESULT: "results"}

# ── Status vocabularies ───────────────────────────────────────────────────

BATCH_STATUS = ("planned", "prepared", "abandoned")
SAMPLE_STATUS = ("planned", "prepared", "consumed", "abandoned")
EXPERIMENT_STATUS = ("planned", "running", "done", "abandoned")

STATUS = {BATCH: BATCH_STATUS, SAMPLE: SAMPLE_STATUS, EXPERIMENT: EXPERIMENT_STATUS}

#: ``datafile.kind`` — ``intermediate`` is what a run leaves behind and nobody
#: was meant to read; it is recorded so lineage is complete, and filtered out
#: of every human-facing view.
DATAFILE_KIND = ("raw", "processed", "figure", "report", "script", "intermediate")

#: The datafile kinds that OUGHT to belong to a sample. A script, a report or
#: the campaign's own notebook is complete without one, so it is never an
#: open question; a raw acquisition with no sample is.
SAMPLE_BEARING_KINDS = ("raw", "processed", "figure", "intermediate")

RESULT_KIND = ("figure", "report", "table", "model", "document", "other")

#: How a record came to exist. Read by the UI to show what a person must check.
SOURCE = ("plan", "ingest", "manual", "agent")

# ── Field declarations ────────────────────────────────────────────────────
# (name, type, required). ``type`` is a Python type or a tuple of them;
# "id" means a record id of the kind named in REFERENCES.

_COMMON = (
    ("id", str, True),
    ("created", str, False),
    ("source", str, False),
    ("needs_review", bool, False),
    ("review_note", str, False),
)

FIELDS: Dict[str, Tuple[Tuple[str, Any, bool], ...]] = {
    BATCH: _COMMON + (
        ("label", str, True),
        ("description", dict, False),
        ("planned_count", int, False),
        ("plan_iteration", int, False),
        ("status", str, False),
    ),
    SAMPLE: _COMMON + (
        ("label", str, True),
        ("batch_id", str, False),
        ("description", dict, False),
        ("status", str, False),
    ),
    EXPERIMENT: _COMMON + (
        ("title", str, True),
        # What the experiment is meant to settle. Plan mode's rule is that
        # without a hypothesis there is nothing to measure and so no
        # experiment, which makes this the field that keeps a planned row
        # readable a month after the plan was approved.
        ("hypothesis", str, False),
        ("sample_ids", list, False),
        ("protocol_ref", str, False),
        ("plan_iteration", int, False),
        ("status", str, False),
        ("performed_on", str, False),
        ("instrument", str, False),
    ),
    DATAFILE: _COMMON + (
        ("path", str, True),
        ("kind", str, False),
        ("sample_ids", list, False),
        ("experiment_id", str, False),
        ("sha256", str, False),
        ("mtime", (int, float), False),
    ),
    RESULT: _COMMON + (
        ("title", str, True),
        ("path", str, False),
        ("kind", str, False),
        ("experiment_id", str, False),
        ("sample_ids", list, False),
        ("derived_from", list, False),
        ("analysis_id", str, False),
        ("verdict", str, False),
        ("script", str, False),
    ),
}

#: Which kind each reference field points at. ``derived_from`` is the lineage
#: edge and may name a datafile or a result, so it is checked against both.
REFERENCES: Dict[str, Dict[str, Tuple[str, ...]]] = {
    SAMPLE: {"batch_id": (BATCH,)},
    EXPERIMENT: {"sample_ids": (SAMPLE,)},
    DATAFILE: {"sample_ids": (SAMPLE,), "experiment_id": (EXPERIMENT,)},
    RESULT: {"sample_ids": (SAMPLE,), "experiment_id": (EXPERIMENT,),
             "derived_from": (DATAFILE, RESULT)},
}

#: Fields holding a list of ids rather than one.
MULTI = {"sample_ids", "derived_from"}

DEFAULT_STATUS = {BATCH: "planned", SAMPLE: "planned", EXPERIMENT: "planned"}


class SchemaError(ValueError):
    """A record that would corrupt the index."""


def required_fields(kind: str) -> Tuple[str, ...]:
    return tuple(name for name, _t, req in FIELDS[kind] if req)


def known_fields(kind: str) -> Tuple[str, ...]:
    return tuple(name for name, _t, _r in FIELDS[kind])


def validate(kind: str, record: Dict[str, Any],
             existing: Optional[Dict[str, set]] = None) -> List[str]:
    """Check one record. Returns problems as sentences; empty means valid.

    ``existing`` maps kind -> set of ids already in the campaign, for the
    dangling-reference check. Omit it to skip that check (useful while a
    record is being assembled).
    """
    problems: List[str] = []
    if kind not in FIELDS:
        return [f"'{kind}' is not a campaign record kind ({', '.join(KINDS)})."]
    if not isinstance(record, dict):
        return [f"A {kind} must be a mapping, not {type(record).__name__}."]

    declared = {name: (typ, req) for name, typ, req in FIELDS[kind]}

    for name in required_fields(kind):
        if not record.get(name):
            problems.append(f"{kind} is missing {name}.")

    for name, value in record.items():
        if name not in declared:
            problems.append(f"{kind} has no field '{name}'.")
            continue
        if value is None:
            continue
        typ, _req = declared[name]
        if not _type_ok(value, typ):
            problems.append(
                f"{kind}.{name} should be {_type_name(typ)}, not {type(value).__name__}.")

    if record.get("id") and not ids.is_record_id(record["id"]):
        problems.append(f"{kind}.id '{record['id']}' is not an "
                        f"{ids.ID_LENGTH}-character record id.")

    allowed = STATUS.get(kind)
    if allowed and record.get("status") and record["status"] not in allowed:
        problems.append(f"{kind}.status '{record['status']}' is not one of "
                        f"{', '.join(allowed)}.")
    for field, vocab in (("kind", DATAFILE_KIND if kind == DATAFILE else
                          RESULT_KIND if kind == RESULT else None),
                         ("source", SOURCE)):
        if vocab and record.get(field) and record[field] not in vocab:
            problems.append(f"{kind}.{field} '{record[field]}' is not one of "
                            f"{', '.join(vocab)}.")

    problems.extend(_reference_problems(kind, record, existing))
    return problems


def _reference_problems(kind: str, record: Dict[str, Any],
                        existing: Optional[Dict[str, set]]) -> List[str]:
    out: List[str] = []
    for field, target_kinds in REFERENCES.get(kind, {}).items():
        value = record.get(field)
        if not value:
            continue
        refs = value if field in MULTI else [value]
        if field in MULTI and not isinstance(value, list):
            continue                      # already reported as a type problem
        for ref in refs:
            if not ids.is_record_id(ref):
                out.append(f"{kind}.{field} '{ref}' is not a record id.")
            elif existing is not None and not any(
                    ref in existing.get(t, ()) for t in target_kinds):
                out.append(f"{kind}.{field} '{ref}' names no "
                           f"{' or '.join(target_kinds)} in this campaign.")
    return out


def _type_ok(value: Any, typ: Any) -> bool:
    """``isinstance``, except that a bool is not an integer here.

    ``True`` passes ``isinstance(True, int)``, so without this a
    ``planned_count`` of ``True`` would be stored and then summed.
    """
    wants_bool = typ is bool or (isinstance(typ, tuple) and bool in typ)
    if isinstance(value, bool) and not wants_bool:
        return False
    return isinstance(value, typ)


def _type_name(typ: Any) -> str:
    if isinstance(typ, tuple):
        return " or ".join(t.__name__ for t in typ)
    return {dict: "an object", list: "a list", str: "a string",
            int: "an integer", bool: "true or false"}.get(typ, typ.__name__)


def empty_campaign(campaign_id: str, title: str = "", objective: str = "") -> Dict[str, Any]:
    """A campaign document with no records yet."""
    doc: Dict[str, Any] = {
        "schema_version": 1,
        "id": campaign_id,
        "title": title or campaign_id,
        "objective": objective,
        "status": "active",
        # How ids for new records are minted. Recorded in the document
        # because it is a property of the campaign, not of the caller that
        # happens to add a record: a campaign whose ids change shape halfway
        # through is the one outcome worth preventing. Absent means random,
        # so a document written before this field reads correctly.
        "id_style": ids.STYLE_RANDOM,
        "notebook_paths": [],
    }
    for kind in KINDS:
        doc[TABLE[kind]] = []
    return doc
