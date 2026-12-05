"""The campaign is plain text, and the index is a disposable view of it.

Stage 1 of docs/proposals/campaign-layer.md: ids a person can transcribe, a
schema that refuses what would corrupt the index and tolerates what a human
has not filled in yet, a store that replaces the document whole under a lock,
and a SQLite projection that rebuilds itself when the text changes.

No model is constructed anywhere here — the campaign layer must be usable
without an agent, and these tests are where that stays true.
"""

import json
import sqlite3
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import pytest

from scilink import campaign
from scilink.campaign import ids, index, schema


def _campaign(tmp_path, cid="CdSeNPs_ElectrodeFabrication_122526"):
    return campaign.init(tmp_path / "camp", cid, title="CdSe electrodes")


# ── ids ───────────────────────────────────────────────────────────────────

def test_record_ids_avoid_the_characters_people_mistype():
    minted = {ids.mint() for _ in range(500)}
    assert all(len(i) == ids.ID_LENGTH for i in minted)
    # 0/O and 1/I/L cannot both occur, so a hand-copied id is unambiguous.
    assert not {c for i in minted for c in i} & set("ILOU")


def test_minting_never_collides_with_an_id_already_taken():
    # A one-character alphabet would collide immediately if `taken` were
    # ignored; exhausting it must not return a duplicate.
    taken = {ids.mint() for _ in range(200)}
    assert ids.mint(taken) not in taken


def test_a_hand_typed_id_is_folded_onto_the_alphabet():
    real = ids.mint()
    typed = real.replace("0", "O").replace("1", "I").lower()
    assert ids.canonical(typed) == real
    assert ids.canonical("A1B2-C3D4") == "A1B2C3D4"
    assert ids.canonical("not an id") == "not an id"


def test_a_campaign_id_is_transcribable_and_a_sentence_is_not():
    assert ids.is_campaign_id("CdSeNPs_ElectrodeFabrication_122526")
    assert not ids.is_campaign_id("has spaces")
    assert not ids.is_campaign_id("ab")
    assert not ids.is_campaign_id("/etc/passwd")


# ── schema ────────────────────────────────────────────────────────────────

def test_an_incomplete_record_is_allowed_but_a_corrupting_one_is_not():
    # A datafile nobody could place is the normal outcome of an ingest, not
    # an error: it becomes an open question instead.
    assert schema.validate(schema.DATAFILE, {"id": ids.mint(), "path": "a.csv"}) == []
    assert schema.validate(schema.SAMPLE, {"id": ids.mint()})          # no label
    assert schema.validate("widget", {})                               # unknown kind
    assert schema.validate(schema.SAMPLE, {"id": "short", "label": "x"})
    assert schema.validate(schema.BATCH, {"id": ids.mint(), "label": "x",
                                          "status": "sideways"})
    assert schema.validate(schema.BATCH, {"id": ids.mint(), "label": "x",
                                          "nonexistent": 1})


def test_a_dangling_reference_is_refused_when_the_campaign_is_known():
    existing = {k: set() for k in schema.KINDS}
    record = {"id": ids.mint(), "label": "s1", "batch_id": ids.mint()}
    assert schema.validate(schema.SAMPLE, record, existing)
    assert schema.validate(schema.SAMPLE, record) == []   # unchecked without it


def test_a_bool_is_not_an_integer_count():
    bad = schema.validate(schema.BATCH,
                          {"id": ids.mint(), "label": "x", "planned_count": True})
    assert any("planned_count" in p for p in bad)


# ── store ─────────────────────────────────────────────────────────────────

def test_init_lays_out_the_campaign_and_refuses_to_overwrite_it(tmp_path):
    camp = _campaign(tmp_path)
    assert camp.path.is_file()
    assert (camp.root / "notebook").is_dir() and (camp.root / "outputs").is_dir()
    assert camp.id == "CdSeNPs_ElectrodeFabrication_122526"
    assert camp.counts() == {k: 0 for k in schema.KINDS}
    with pytest.raises(campaign.CampaignError):
        campaign.init(camp.root, "Another_Campaign_010126")


def test_init_refuses_an_untranscribable_campaign_id(tmp_path):
    with pytest.raises(campaign.CampaignError):
        campaign.init(tmp_path / "c", "not a valid id")


def test_records_are_added_with_minted_ids_and_default_status(tmp_path):
    camp = _campaign(tmp_path)
    batch = camp.add(schema.BATCH, {"label": "Nd PAA plate", "planned_count": 24})
    assert ids.is_record_id(batch)
    assert camp.get(batch)["status"] == "planned"
    assert camp.get(batch)["_kind"] == schema.BATCH
    sample = camp.add(schema.SAMPLE, {"label": "A1", "batch_id": batch})
    assert camp.get(sample)["batch_id"] == batch


def test_a_record_may_reference_one_added_in_the_same_call(tmp_path):
    camp = _campaign(tmp_path)
    batch = camp.add(schema.BATCH, {"label": "plate"})
    # 24 wells in one locked write, not 24 rewrites of the document.
    minted = camp.add_many(schema.SAMPLE,
                           [{"label": f"W{i}", "batch_id": batch} for i in range(24)])
    assert len(set(minted)) == 24
    assert camp.counts()[schema.SAMPLE] == 24


def test_a_rejected_batch_of_records_leaves_nothing_behind(tmp_path):
    camp = _campaign(tmp_path)
    with pytest.raises(schema.SchemaError):
        camp.add_many(schema.SAMPLE, [{"label": "ok"}, {"no_label": True}])
    assert camp.counts()[schema.SAMPLE] == 0


def test_update_merges_and_clears_a_review_flag(tmp_path):
    camp = _campaign(tmp_path)
    rid = camp.add(schema.DATAFILE, {"path": "raw/a.csv", "kind": "raw",
                                     "needs_review": True, "review_note": "which sample?"})
    assert camp.open_questions()["needs_review"]
    camp.update(rid, {"needs_review": None, "review_note": None})
    assert camp.open_questions()["needs_review"] == []
    assert camp.get(rid)["path"] == "raw/a.csv"


def test_a_record_from_get_can_be_handed_straight_back_to_update(tmp_path):
    camp = _campaign(tmp_path)
    rid = camp.add(schema.SAMPLE, {"label": "A1"})
    record = camp.get(rid)                      # carries the _kind tag
    camp.update(rid, {**record, "label": "A1 repeat"})
    assert camp.get(rid)["label"] == "A1 repeat"


def test_link_appends_once_and_refuses_a_single_valued_field(tmp_path):
    camp = _campaign(tmp_path)
    sample = camp.add(schema.SAMPLE, {"label": "A1"})
    exp = camp.add(schema.EXPERIMENT, {"title": "turbidity screen"})
    camp.link(exp, sample, "sample_ids")
    camp.link(exp, sample, "sample_ids")
    assert camp.get(exp)["sample_ids"] == [sample]
    with pytest.raises(campaign.CampaignError):
        camp.link(exp, sample, "batch_id")


def test_a_read_only_campaign_can_be_queried_but_never_written(tmp_path):
    camp = _campaign(tmp_path)
    camp.add(schema.SAMPLE, {"label": "A1"})
    other = campaign.open_campaign(camp.root, read_only=True)
    assert other.counts()[schema.SAMPLE] == 1
    for call in (lambda: other.add(schema.SAMPLE, {"label": "B1"}),
                 lambda: other.update("whatever", {"label": "x"}),
                 lambda: other.set_meta(title="mine now")):
        with pytest.raises(campaign.ReadOnlyCampaign):
            call()


def test_the_document_is_replaced_whole_and_a_backup_is_kept(tmp_path):
    camp = _campaign(tmp_path)
    camp.add(schema.SAMPLE, {"label": "A1"})
    camp.add(schema.SAMPLE, {"label": "A2"})
    assert camp.path.with_suffix(".json.bak").is_file()
    # No partial file: whatever is on disk parses.
    assert json.loads(camp.path.read_text())["samples"][0]["label"] == "A1"


def test_hand_editing_the_document_is_what_the_store_reads_next(tmp_path):
    camp = _campaign(tmp_path)
    rid = camp.add(schema.SAMPLE, {"label": "typo"})
    doc = json.loads(camp.path.read_text())
    doc["samples"][0]["label"] = "fixed by hand"
    camp.path.write_text(json.dumps(doc, indent=2))
    assert camp.get(rid)["label"] == "fixed by hand"


def test_a_half_finished_hand_edit_says_so_instead_of_crashing_oddly(tmp_path):
    camp = _campaign(tmp_path)
    camp.path.write_text('{"id": "x", "samples": [')
    with pytest.raises(campaign.CampaignError, match="not valid JSON"):
        camp.document()


def test_discover_finds_campaigns_under_a_session_root(tmp_path):
    campaign.init(tmp_path / "one", "First_Campaign_010126")
    campaign.init(tmp_path / "nested" / "two", "Second_Campaign_010226")
    found = {c["id"] for c in campaign.discover(tmp_path)}
    assert found == {"First_Campaign_010126", "Second_Campaign_010226"}


# ── open questions ────────────────────────────────────────────────────────

def test_open_questions_are_queries_not_a_stored_todo_list(tmp_path):
    camp = _campaign(tmp_path)
    batch = camp.add(schema.BATCH, {"label": "plate", "planned_count": 2})
    sample = camp.add(schema.SAMPLE, {"label": "A1", "batch_id": batch})
    exp = camp.add(schema.EXPERIMENT, {"title": "screen", "sample_ids": [sample]})
    camp.add(schema.DATAFILE, {"path": "notebook/mystery.csv", "kind": "raw"})

    q = camp.open_questions()
    assert len(q["unplaced"]) == 1
    assert {r["id"] for r in q["planned"]} == {batch, exp}

    # Running the experiment removes it from the open list with no bookkeeping
    # anywhere else: the todo was a join all along.
    camp.update(exp, {"status": "done"})
    assert {r["id"] for r in camp.open_questions()["planned"]} == {batch}


# ── concurrent writers ────────────────────────────────────────────────────

def test_two_threads_adding_at_once_lose_nothing(tmp_path):
    """Read-modify-write without a lock is how the learned-knowledge stores
    used to drop each other's records (tests/test_store_locks_concurrency.py).
    A campaign has the same shape and takes the same lock."""
    camp = _campaign(tmp_path)
    errors = []

    def add(prefix):
        try:
            for i in range(20):
                camp.add(schema.SAMPLE, {"label": f"{prefix}{i}"})
        except BaseException as exc:          # pragma: no cover - a failure path
            errors.append(exc)

    threads = [threading.Thread(target=add, args=(p,)) for p in ("A", "B", "C")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    assert not errors
    labels = [r["label"] for r in camp.records(schema.SAMPLE)]
    assert len(labels) == 60
    assert len(set(labels)) == 60
    assert len({r["id"] for r in camp.records(schema.SAMPLE)}) == 60


def test_two_processes_adding_at_once_lose_nothing(tmp_path):
    """Threads share the in-process lock; separate processes exercise flock,
    which is what two sessions on one campaign actually hit."""
    camp = _campaign(tmp_path)
    repo = Path(__file__).resolve().parents[1]
    script = textwrap.dedent(f"""
        import sys
        sys.path.insert(0, {str(repo)!r})
        from scilink import campaign
        from scilink.campaign import schema
        camp = campaign.open_campaign({str(camp.root)!r})
        for i in range(15):
            camp.add(schema.SAMPLE, {{"label": sys.argv[1] + str(i)}})
    """)
    procs = [subprocess.Popen([sys.executable, "-c", script, prefix])
             for prefix in ("P", "Q")]
    for p in procs:
        assert p.wait(timeout=120) == 0

    labels = [r["label"] for r in camp.records(schema.SAMPLE)]
    assert len(labels) == 30 and len(set(labels)) == 30


# ── index ─────────────────────────────────────────────────────────────────

def test_the_index_joins_samples_to_their_batch(tmp_path):
    camp = _campaign(tmp_path)
    batch = camp.add(schema.BATCH, {"label": "Nd PAA plate"})
    camp.add_many(schema.SAMPLE, [{"label": f"W{i}", "batch_id": batch}
                                  for i in range(3)])
    rows = index.query(camp, 'SELECT s.label AS well, b.label AS batch '
                             'FROM samples s JOIN batches b ON s.batch_id = b.id '
                             'ORDER BY well')
    assert [r["well"] for r in rows] == ["W0", "W1", "W2"]
    assert {r["batch"] for r in rows} == {"Nd PAA plate"}


def test_multi_valued_references_become_joinable_link_tables(tmp_path):
    camp = _campaign(tmp_path)
    s1 = camp.add(schema.SAMPLE, {"label": "A1"})
    s2 = camp.add(schema.SAMPLE, {"label": "A2"})
    exp = camp.add(schema.EXPERIMENT, {"title": "screen", "sample_ids": [s1, s2]})
    rows = index.query(camp, 'SELECT ref_id FROM experiments_sample_ids '
                             'WHERE experiment_id = ?', (exp,))
    assert {r["ref_id"] for r in rows} == {s1, s2}
    assert "experiments_sample_ids" in index.tables(camp)


def test_which_samples_have_data_but_no_result(tmp_path):
    """The question the status view is for, as one query."""
    camp = _campaign(tmp_path)
    measured, analysed = camp.add_many(
        schema.SAMPLE, [{"label": "measured"}, {"label": "analysed"}])
    camp.add(schema.DATAFILE, {"path": "a.csv", "kind": "raw", "sample_ids": [measured]})
    d2 = camp.add(schema.DATAFILE, {"path": "b.csv", "kind": "raw",
                                    "sample_ids": [analysed]})
    camp.add(schema.RESULT, {"title": "fit", "sample_ids": [analysed],
                             "derived_from": [d2]})
    rows = index.query(camp, """
        SELECT s.label FROM samples s
        JOIN datafiles_sample_ids d ON d.ref_id = s.id
        WHERE s.id NOT IN (SELECT ref_id FROM results_sample_ids)
    """)
    assert [r["label"] for r in rows] == ["measured"]


def test_the_index_rebuilds_itself_when_the_document_changes(tmp_path):
    camp = _campaign(tmp_path)
    camp.add(schema.SAMPLE, {"label": "first"})
    assert len(index.query(camp, "SELECT id FROM samples")) == 1
    camp.add(schema.SAMPLE, {"label": "second"})
    assert len(index.query(camp, "SELECT id FROM samples")) == 2


def test_deleting_the_index_costs_nothing(tmp_path):
    camp = _campaign(tmp_path)
    camp.add(schema.SAMPLE, {"label": "A1"})
    index.query(camp, "SELECT id FROM samples")
    index.index_path(camp.root).unlink()
    assert len(index.query(camp, "SELECT id FROM samples")) == 1


def test_a_truncated_index_is_rebuilt_rather_than_trusted(tmp_path):
    camp = _campaign(tmp_path)
    camp.add(schema.SAMPLE, {"label": "A1"})
    index.query(camp, "SELECT id FROM samples")
    index.index_path(camp.root).write_bytes(b"not a database")
    assert len(index.query(camp, "SELECT id FROM samples")) == 1


def test_only_a_single_select_runs_against_the_index(tmp_path):
    camp = _campaign(tmp_path)
    camp.add(schema.SAMPLE, {"label": "A1"})
    for sql in ("DELETE FROM samples",
                "UPDATE samples SET label = 'x'",
                "DROP TABLE samples",
                "SELECT 1; DROP TABLE samples",
                "PRAGMA table_info(samples)",
                "ATTACH DATABASE '/tmp/x.db' AS x"):
        with pytest.raises(index.QueryRefused):
            index.query(camp, sql)
    assert camp.counts()[schema.SAMPLE] == 1


def test_a_write_through_the_connection_is_refused_by_sqlite_too(tmp_path):
    """Belt and braces: the regex is the first line, read-only mode the second."""
    camp = _campaign(tmp_path)
    conn = index.connect(camp)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE sneaky (x)")
    finally:
        conn.close()


def test_a_query_result_is_capped(tmp_path):
    camp = _campaign(tmp_path)
    camp.add_many(schema.SAMPLE, [{"label": f"S{i}"} for i in range(40)])
    assert len(index.query(camp, "SELECT id FROM samples", limit=10)) == 10


def test_a_real_campaigns_volume_is_one_document_and_one_join(tmp_path):
    """Sized from the campaign the proposal measured: 17 batches, 22 samples,
    531 datafiles, 20 results. The point is that this is unremarkable — one
    JSON document and one SQL join, not a scale problem."""
    camp = _campaign(tmp_path)
    batches = camp.add_many(schema.BATCH, [{"label": f"B{i}"} for i in range(17)])
    samples = camp.add_many(schema.SAMPLE, [
        {"label": f"S{i}", "batch_id": batches[i % len(batches)]} for i in range(22)])
    camp.add_many(schema.DATAFILE, [
        {"path": f"analysis/results/run_{i}/out.csv", "kind": "intermediate",
         "sample_ids": [samples[i % len(samples)]]} for i in range(531)])
    camp.add_many(schema.RESULT, [{"title": f"report {i}", "kind": "report"}
                                  for i in range(20)])

    assert camp.counts() == {schema.BATCH: 17, schema.SAMPLE: 22,
                             schema.EXPERIMENT: 0, schema.DATAFILE: 531,
                             schema.RESULT: 20}
    rows = index.query(camp, """
        SELECT b.label AS batch, COUNT(DISTINCT d.datafile_id) AS files
        FROM batches b
        JOIN samples s ON s.batch_id = b.id
        JOIN datafiles_sample_ids d ON d.ref_id = s.id
        GROUP BY b.id ORDER BY files DESC, batch
    """, limit=100)
    assert len(rows) == 17
    assert sum(r["files"] for r in rows) == 531


def test_an_object_field_survives_the_projection_as_json(tmp_path):
    camp = _campaign(tmp_path)
    camp.add(schema.SAMPLE, {"label": "A1",
                             "description": {"metal": "Nd", "ligand": "PAA"}})
    [row] = index.query(camp, "SELECT json_extract(description, '$.metal') AS metal "
                              "FROM samples")
    assert row["metal"] == "Nd"
