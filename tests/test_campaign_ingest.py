"""Ingest reads inside the file, and asks once when it cannot.

Stage 2 of docs/proposals/campaign-layer.md. Three rules, each from what the
real campaign showed:

- content evidence links, filename evidence only proposes (509 of 531 files
  there had no sample inferable from their path);
- a large miss is ONE question, not a hundred, and writes nothing;
- a format with no reader is a request for that instrument's file schema,
  once per format.

A .skax is built here the way SkanIt writes one — a zip of .NET DataContract
XML where shared objects appear once with a z:Id and as z:Ref afterwards —
because resolving those references is the difference between reading 96 wells
and reading none. No model is constructed anywhere in this file.
"""

import zipfile

import pytest

from scilink import campaign
from scilink.campaign import ingest, readers, schema

ROWS = "ABCDEFGH"


def _campaign(tmp_path):
    return campaign.init(tmp_path / "camp", "Phosphate_LnSeparations_101226")


# ── a .skax, built the way SkanIt writes one ──────────────────────────────

def _skax(path, loaded=4, wells=8, plate="Plate 1"):
    """A session export with `loaded` wells of content out of `wells`.

    The second and later wells reference the first well's sample content by
    z:Ref, which is what the real files do.
    """
    parts = []
    for i in range(wells):
        row, col = divmod(i, 12)
        if i < loaded:
            if i == 0:
                content = (
                    '<Contents z:Id="118" z:Size="1">'
                    '<ReplicateContent z:Id="119" i:type="Sample">'
                    '<Name z:Id="120">Un0001</Name>'
                    '<Concentration>0</Concentration><Dilution>1</Dilution>'
                    '<Groups z:Id="121" z:Size="1"><SampleGroup z:Id="122">'
                    '<Name z:Id="123">Group 1</Name></SampleGroup></Groups>'
                    '<SampleType>Unknown</SampleType>'
                    '</ReplicateContent></Contents>')
            else:
                # The reference form: the content lives at z:Id 119.
                content = ('<Contents z:Id="%d" z:Size="1">'
                           '<ReplicateContent z:Ref="119" i:nil="true"/>'
                           '</Contents>' % (300 + i))
            replicate = ('<Replicate z:Id="%d" i:type="ReaderReplicate">%s'
                         '<Sample z:Ref="119" i:nil="true"/></Replicate>'
                         % (400 + i, content))
        else:
            replicate = '<Replicate i:nil="true"/>'
        parts.append(f'<Well z:Id="{500 + i}"><Id>w{i}</Id>{replicate}'
                     f'<WellLocationX>{row}</WellLocationX>'
                     f'<WellLocationY>{col}</WellLocationY></Well>')

    session = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<Session xmlns:z="http://schemas.microsoft.com/2003/10/Serialization/" '
        'xmlns:i="http://www.w3.org/2001/XMLSchema-instance">'
        f'<Plates z:Id="112" z:Size="1"><Plate z:Id="113"><Id>p1</Id>'
        f'<Name z:Id="114">{plate}</Name>'
        f'<Wells z:Id="115" z:Size="{wells}">{"".join(parts)}</Wells>'
        '</Plate></Plates></Session>')
    header = ('<?xml version="1.0" encoding="utf-8"?><SessionContainer>'
              '<OriginalLoadPath>C:\\CompletedRuns\\run.skax</OriginalLoadPath>'
              '</SessionContainer>')
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Session.xml", session)
        z.writestr("Header.xml", header)
        z.writestr("Measurements.data", b"\x00\x01")
    return path


# ── readers ───────────────────────────────────────────────────────────────

def test_a_skax_yields_its_plate_wells_and_samples(tmp_path):
    manifest = readers.probe(_skax(tmp_path / "112026_NdNO33_PAA.skax",
                                   loaded=4, wells=8))
    assert manifest.reader == "skanit"
    assert manifest.container == "Plate 1"
    assert [e.position for e in manifest.entries] == [f"A{i}" for i in range(1, 9)]
    assert manifest.detail == {"wells": 8, "loaded": 4, "empty": 4,
                               "original_path": "C:\\CompletedRuns\\run.skax",
                               "labels_are_instrument_defaults": True}


def test_wells_that_reference_the_first_wells_content_are_resolved(tmp_path):
    """z:Ref is why a naive walk reads 96 empty wells."""
    manifest = readers.probe(_skax(tmp_path / "a.skax", loaded=4, wells=4))
    assert [e.label for e in manifest.entries] == ["Un0001"] * 4
    assert all(e.detail.get("Group") == "Group 1" for e in manifest.entries)
    assert all(not e.detail.get("empty") for e in manifest.entries)


def test_an_empty_well_is_reported_but_marked_not_minted(tmp_path):
    manifest = readers.probe(_skax(tmp_path / "a.skax", loaded=2, wells=6))
    empty = [e for e in manifest.entries if e.detail.get("empty")]
    assert [e.position for e in empty] == ["A3", "A4", "A5", "A6"]
    assert [e.label for e in empty] == ["A3", "A4", "A5", "A6"]


def test_instrument_default_labels_are_flagged_as_carrying_no_identity(tmp_path):
    assert readers.probe(_skax(tmp_path / "a.skax", loaded=2, wells=2)) \
        .detail["labels_are_instrument_defaults"]


def test_a_table_is_read_by_its_sample_and_well_columns(tmp_path):
    p = tmp_path / "120126_DyNO33_PAA_pH.csv"
    p.write_text("Well,Sample,pH\nA1,Buffer,7.1\nA2,PAA,6.4\nA2,PAA,6.4\n")
    manifest = readers.probe(p)
    assert [(e.label, e.position) for e in manifest.entries] == [
        ("Buffer", "A1"), ("PAA", "A2")]
    assert manifest.detail["columns"] == ["Well", "Sample", "pH"]


def test_a_table_with_no_identifying_column_is_no_evidence(tmp_path):
    p = tmp_path / "numbers.csv"
    p.write_text("time,signal\n0,1.2\n1,1.4\n")
    assert readers.probe(p) is None


def test_a_reader_that_raises_contributes_no_evidence(tmp_path):
    @readers.register(".boom", name="explodes")
    def _boom(path):
        raise RuntimeError("nope")

    p = tmp_path / "x.boom"
    p.write_text("whatever")
    assert readers.probe(p) is None
    assert readers.has_reader(p)          # claimed, just unable


def test_a_registered_reader_turns_a_format_into_content_evidence(tmp_path):
    @readers.register(".mydata", name="my instrument")
    def _mine(path):
        return readers.Manifest(container="tray 7",
                                entries=[readers.Entry(label="S1")])

    camp = _campaign(tmp_path)
    (camp.root / "notebook" / "anything.mydata").write_text("x")
    [proposal] = ingest.scan(camp).data
    assert proposal.evidence == ingest.CONTENT
    assert proposal.batch_label == "anything (tray 7)"
    assert proposal.detail["container"] == "tray 7"
    assert proposal.sample_labels == ["S1"]
    assert not proposal.needs_review


def test_well_names_are_one_based_letters_over_zero_based_indices():
    assert readers.well_name(0, 0) == "A1"
    assert readers.well_name(7, 11) == "H12"
    assert readers.well_name(-1, 0) is None
    assert readers.well_name("x", 0) is None


# ── classification and the name convention ────────────────────────────────

def test_the_campaign_notebook_is_never_a_sample():
    """It parses cleanly as MMDDYY_Descriptor and became a specimen called
    'Phosphate' in the measured campaign, so it is classified out first."""
    assert ingest.classify("101426_Phosphate_Campaign_Notebook.txt") == ingest.NARRATIVE
    assert ingest.parse_name("101426_Phosphate_Campaign_Notebook")   # it does parse


def test_scripts_and_backups_are_not_data():
    # The five files the convention refused in the real campaign.
    for name, expect in (("skax_lib.py", ingest.SCRIPT),
                         ("saturation_screening_v2.py", ingest.SCRIPT),
                         ("ConditionsBackup.txt", ingest.NOTE),
                         ("protocol.md", ingest.NOTE),
                         ("112026_NdNO33_PAA.skax", ingest.DATA)):
        assert ingest.classify(name) == expect, name


def test_the_descriptor_keeps_every_token_after_the_date():
    """Taking the first token collapsed two conditions into one batch."""
    a = ingest.parse_name("102226_DyNO33_NaDBP")
    b = ingest.parse_name("102226_DyNO33_NaH2PO4")
    assert a["date"] == b["date"] == "102226"
    assert a["descriptor"] == "DyNO33_NaDBP"
    assert b["descriptor"] == "DyNO33_NaH2PO4"
    assert a["descriptor"] != b["descriptor"]


def test_a_name_that_is_not_the_convention_is_not_forced_into_it():
    assert ingest.parse_name("whole_plate_turbidity_control") is None
    assert ingest.parse_name("991326_Impossible") is None      # month 99
    assert ingest.parse_name("101426") is None                 # no descriptor


# ── the evidence ladder ───────────────────────────────────────────────────

def test_content_links_and_a_filename_only_proposes(tmp_path):
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    _skax(nb / "112026_NdNO33_PAA.skax", loaded=3, wells=3)
    (nb / "112026_DyNO33_PAA.dat").write_text("binary-ish, no reader")

    plan = ingest.scan(camp)
    by_name = {p.path.name: p for p in plan.data}

    rich = by_name["112026_NdNO33_PAA.skax"]
    assert rich.evidence == ingest.CONTENT and not rich.needs_review
    assert rich.batch_label == "112026_NdNO33_PAA" and len(rich.sample_labels) == 3
    assert rich.detail["container"] == "Plate 1"

    weak = by_name["112026_DyNO33_PAA.dat"]
    assert weak.evidence == ingest.NAME and weak.needs_review
    assert weak.batch_label == "112026_DyNO33_PAA"


def test_applying_a_plan_writes_the_records_and_flags_the_weak_ones(tmp_path):
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    _skax(nb / "112026_NdNO33_PAA.skax", loaded=3, wells=5)
    (nb / "112026_DyNO33_PAA.dat").write_text("no reader")

    written = ingest.apply(camp, ingest.scan(camp))
    assert written[schema.DATAFILE] == 2
    # 3 loaded wells + 1 sample for the filename-only file.
    assert written[schema.SAMPLE] == 4
    assert written[schema.BATCH] == 2

    reviewed = {r.get("label") or r.get("path") for r in
                camp.open_questions()["needs_review"]}
    assert "112026_DyNO33_PAA" in reviewed            # the batch from a filename
    assert "Plate 1" not in reviewed                  # read from the file


def test_empty_wells_are_not_minted_as_samples(tmp_path):
    camp = _campaign(tmp_path)
    _skax(camp.root / "notebook" / "112026_NdNO33_PAA.skax", loaded=2, wells=12)
    written = ingest.apply(camp, ingest.scan(camp))
    assert written[schema.SAMPLE] == 2


def test_the_well_identifies_a_sample_the_instrument_only_numbered(tmp_path):
    """SkanIt writes Un0001 for every unknown, so naming samples after the
    instrument's label would collapse a plate into one sample."""
    camp = _campaign(tmp_path)
    _skax(camp.root / "notebook" / "112026_Run.skax", loaded=3, wells=3)
    ingest.apply(camp, ingest.scan(camp))
    assert [r["label"] for r in camp.records(schema.SAMPLE)] == ["A1", "A2", "A3"]


def test_a_name_a_person_chose_wins_over_the_well(tmp_path):
    @readers.register(".named", name="named plate")
    def _named(path):
        return readers.Manifest(container="tray", entries=[
            readers.Entry(label="Nd 5 mM", position="A1"),
            readers.Entry(label="Dy 5 mM", position="A2")])

    camp = _campaign(tmp_path)
    (camp.root / "notebook" / "run.named").write_text("x")
    ingest.apply(camp, ingest.scan(camp))
    assert [r["label"] for r in camp.records(schema.SAMPLE)] == ["Nd 5 mM", "Dy 5 mM"]


def test_an_unplaceable_file_is_registered_rather_than_dropped(tmp_path):
    camp = _campaign(tmp_path)
    (camp.root / "notebook" / "mystery.dat").write_text("?")
    plan = ingest.scan(camp)
    assert plan.unresolved and not plan.blocked
    ingest.apply(camp, plan)
    [unplaced] = camp.open_questions()["unplaced"]
    assert unplaced["path"] == "notebook/mystery.dat"
    assert "does not match" in unplaced["review_note"]


def test_running_ingest_twice_over_an_inbox_changes_nothing(tmp_path):
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    _skax(nb / "112026_NdNO33_PAA.skax", loaded=3, wells=3)
    (nb / "112026_DyNO33_PAA.dat").write_text("x")

    first = ingest.apply(camp, ingest.scan(camp))
    before = camp.counts()
    second = ingest.apply(camp, ingest.scan(camp))
    assert camp.counts() == before
    assert second["skipped"] == 2 and first["skipped"] == 0


def test_two_runs_the_instrument_both_calls_plate_1_stay_two_batches(tmp_path):
    """Every one of the 21 exports in the measured campaign names its plate
    'Plate 1'. Trusting that name merged twenty plates into one batch; the
    run's own date and descriptor are what tell them apart."""
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    _skax(nb / "112026_DyNO33_PAA.skax", loaded=2, wells=2, plate="Plate 1")
    _skax(nb / "112126_NdNO33_PAA.skax", loaded=2, wells=2, plate="Plate 1")
    ingest.apply(camp, ingest.scan(camp))
    assert {r["label"] for r in camp.records(schema.BATCH)} == {
        "112026_DyNO33_PAA", "112126_NdNO33_PAA"}
    assert camp.counts()[schema.SAMPLE] == 4          # A1/A2 of each plate
    assert all(r["description"]["container"] == "Plate 1"
               for r in camp.records(schema.BATCH))


def test_a_file_outside_the_convention_still_gets_a_distinct_batch(tmp_path):
    """whole_plate_turbidity_control.skax has no date in its name — the
    filename convention refused it, and reading inside recovered it."""
    camp = _campaign(tmp_path)
    _skax(camp.root / "notebook" / "whole_plate_turbidity_control.skax",
          loaded=2, wells=2, plate="Plate 1")
    [p] = ingest.scan(camp).data
    assert p.evidence == ingest.CONTENT
    assert p.batch_label == "whole_plate_turbidity_control (Plate 1)"


def test_scripts_and_the_narrative_are_registered_but_own_no_sample(tmp_path):
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    (nb / "skax_lib.py").write_text("# helper")
    (nb / "101426_Phosphate_Campaign_Notebook.txt").write_text("Ran the Dy plate.")
    ingest.apply(camp, ingest.scan(camp))
    assert camp.counts()[schema.SAMPLE] == 0
    kinds = {r["path"]: r["kind"] for r in camp.records(schema.DATAFILE)}
    assert kinds["notebook/skax_lib.py"] == "script"
    assert kinds["notebook/101426_Phosphate_Campaign_Notebook.txt"] == "report"


def test_a_script_is_settled_by_its_classification_not_left_pending(tmp_path):
    """They were classified correctly, so they are not open questions — a
    tray that nags about every helper script forever is one nobody reads."""
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    (nb / "skax_lib.py").write_text("# helper")
    (nb / "110626_Phosphate_Campaign_Notebook.txt").write_text("notes")
    (nb / "ConditionsBackup.txt").write_text("old conditions")
    (nb / "mystery.dat").write_text("?")        # this one IS a question
    ingest.apply(camp, ingest.scan(camp))

    questions = camp.open_questions()
    assert [r["path"] for r in questions["unplaced"]] == ["notebook/mystery.dat"]
    assert [r["path"] for r in questions["needs_review"]] == ["notebook/mystery.dat"]
    assert camp.counts()[schema.DATAFILE] == 4      # all four are recorded


# ── asking once ───────────────────────────────────────────────────────────

def test_a_large_miss_asks_one_question_and_writes_nothing(tmp_path):
    camp = _campaign(tmp_path)
    outputs = camp.root / "notebook" / "results"
    outputs.mkdir(parents=True)
    for i in range(30):
        (outputs / f"out_{i}.dat").write_text("?")

    plan = ingest.scan(camp)
    assert plan.blocked
    assert "30 of 30" in plan.block_question and "100%" in plan.block_question
    assert "results" in plan.block_question
    with pytest.raises(ingest.IngestBlocked):
        ingest.apply(camp, plan)
    assert camp.counts()[schema.DATAFILE] == 0


def test_a_small_miss_stays_a_per_file_question(tmp_path):
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    for i in range(9):
        _skax(nb / f"11200{i}_Run.skax", loaded=1, wells=1)
    (nb / "odd.dat").write_text("?")

    plan = ingest.scan(camp)
    assert not plan.blocked
    assert len(plan.unresolved) == 1
    ingest.apply(camp, plan)
    assert len(camp.open_questions()["unplaced"]) == 1


def test_the_threshold_can_be_lowered_to_ingest_anyway(tmp_path):
    camp = _campaign(tmp_path)
    outputs = camp.root / "notebook"
    for i in range(30):
        (outputs / f"out_{i}.dat").write_text("?")
    plan = ingest.scan(camp, ask_threshold=1.01)
    assert not plan.blocked
    assert ingest.apply(camp, plan)[schema.DATAFILE] == 30


def test_only_unresolved_files_count_toward_the_block(tmp_path):
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    for i in range(20):
        _skax(nb / f"1120{i:02d}_Run.skax", loaded=1, wells=1)
    for i in range(10):
        (nb / f"out_{i}.dat").write_text("?")
    plan = ingest.scan(camp)
    assert not plan.blocked            # 10 of 30 is under the half share
    assert len(plan.unresolved) == 10


# ── asking for a file schema ──────────────────────────────────────────────

def test_a_format_with_no_reader_is_asked_about_once_not_per_file(tmp_path):
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    for i in range(5):
        (nb / f"11200{i}_Run.hdf5").write_text("?")
    (nb / "112009_Run.spc").write_text("?")

    plan = ingest.scan(camp)
    requests = {r.suffix: r for r in plan.schema_requests}
    assert set(requests) == {".hdf5", ".spc"}
    assert requests[".hdf5"].count == 5
    q = requests[".hdf5"].question
    assert "sample identity" in q and "well or channel index" in q
    assert "acquisition time" in q


def test_a_format_a_reader_handles_is_not_asked_about(tmp_path):
    camp = _campaign(tmp_path)
    _skax(camp.root / "notebook" / "112026_Run.skax", loaded=1, wells=1)
    assert ingest.scan(camp).schema_requests == []


# ── the adjudicator seam ──────────────────────────────────────────────────

def test_an_adjudicator_can_resolve_what_the_deterministic_pass_could_not(tmp_path):
    """Where stage 3 attaches an agent. The deterministic pass hands it a
    short list; nothing here calls a model."""
    camp = _campaign(tmp_path)
    for i in range(30):
        (camp.root / "notebook" / f"plate_scan_{i}.dat").write_text("?")

    def adjudicator(plan):
        for proposal in plan.unresolved:
            proposal.evidence = ingest.NAME
            proposal.reason = "an agent recognised the run from the notebook text"
            proposal.batch_label = "recovered plate"
            proposal.sample_labels = [proposal.path.stem]
        return plan

    plan = ingest.scan(camp, adjudicator=adjudicator)
    assert not plan.blocked               # the ask rule runs after adjudication
    written = ingest.apply(camp, plan)
    assert written[schema.BATCH] == 1 and written[schema.SAMPLE] == 30
    assert all(r.get("needs_review") for r in camp.records(schema.SAMPLE))


def test_an_adjudicator_that_resolves_nothing_still_blocks(tmp_path):
    camp = _campaign(tmp_path)
    for i in range(30):
        (camp.root / "notebook" / f"x_{i}.dat").write_text("?")
    plan = ingest.scan(camp, adjudicator=lambda p: p)
    assert plan.blocked


# ── scanning ──────────────────────────────────────────────────────────────

def test_an_absent_inbox_says_so_rather_than_raising(tmp_path):
    camp = _campaign(tmp_path)
    plan = ingest.scan(camp, tmp_path / "nowhere")
    assert plan.blocked and "No such directory" in plan.block_question


def test_scratch_and_hidden_directories_are_left_out(tmp_path):
    camp = _campaign(tmp_path)
    nb = camp.root / "notebook"
    (nb / "_scratch").mkdir()
    (nb / "_scratch" / "tmp.dat").write_text("?")
    (nb / ".DS_Store").write_text("?")
    _skax(nb / "112026_Run.skax", loaded=1, wells=1)
    assert [p.path.name for p in ingest.scan(camp).proposals] == ["112026_Run.skax"]


def test_a_datafile_records_its_content_hash_so_a_repeat_is_recognised(tmp_path):
    camp = _campaign(tmp_path)
    _skax(camp.root / "notebook" / "112026_Run.skax", loaded=1, wells=1)
    ingest.apply(camp, ingest.scan(camp))
    [record] = camp.records(schema.DATAFILE)
    assert len(record["sha256"]) == 64
