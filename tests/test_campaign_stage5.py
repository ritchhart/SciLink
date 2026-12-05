"""Stage 5: the views both surfaces read, the words they read them in, the CLI.

The point of the stage is that there is ONE answer: ``scilink campaign show``
prints what stage 6's endpoint will return. So most of these tests are about
the view functions, and the CLI tests only check that it prints the view
rather than computing a second one — which is why several of them run the
real ``main()`` and compare its output against the view's own numbers.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scilink.campaign import ids, plans, schema, store, views       # noqa: E402
from scilink.cli import campaign as cli                             # noqa: E402
from scilink.ui import vocabulary as V                              # noqa: E402


@pytest.fixture
def camp(tmp_path):
    """A small campaign with a batch, samples, an experiment, data, a result."""
    c = store.init(tmp_path / "camp", "Stage5_Campaign_120526",
                   title="Stage 5", objective="Does the view hold?")
    batch = c.add(schema.BATCH, {"label": "Plate 1", "status": "prepared"})
    a1 = c.add(schema.SAMPLE, {"label": "A1", "batch_id": batch,
                               "status": "prepared"})
    a2 = c.add(schema.SAMPLE, {"label": "A2", "batch_id": batch,
                               "status": "prepared"})
    exp = c.add(schema.EXPERIMENT, {"title": "Turbidity screen",
                                    "sample_ids": [a1, a2], "status": "done"})
    raw = c.add(schema.DATAFILE, {"path": str(tmp_path / "plate1.csv"),
                                  "kind": "raw", "experiment_id": exp,
                                  "sample_ids": [a1, a2]})
    orphan = c.add(schema.DATAFILE, {"path": str(tmp_path / "unknown.csv"),
                                     "kind": "raw"})
    fig = c.add(schema.RESULT, {"title": "Signal heatmap", "kind": "figure",
                                "path": str(tmp_path / "heatmap.png"),
                                "derived_from": [raw], "sample_ids": [a1],
                                "experiment_id": exp, "verdict": "pass"})
    c.add(schema.RESULT, {"title": "Onset table", "kind": "table",
                          "path": str(tmp_path / "onsets.csv"),
                          "derived_from": [fig], "needs_review": True,
                          "review_note": "two wells unresolved"})
    plans.register_planned(c.root, [{"title": "pH series", "hypothesis": "pH 3"}],
                           iteration=1)
    c.ids = {"batch": batch, "a1": a1, "a2": a2, "exp": exp, "raw": raw,
             "orphan": orphan, "fig": fig}
    return c


def _run(argv, capsys):
    """Run the real CLI and return (exit code, everything it printed).

    Both streams, because a refusal goes to stderr and a reader should not
    have to know which stream a given message chose.
    """
    old = sys.argv
    sys.argv = ["scilink campaign", *argv]
    try:
        code = cli.main()
    finally:
        sys.argv = old
    captured = capsys.readouterr()
    return code, captured.out + captured.err


# ── the status view ───────────────────────────────────────────────────────

def test_status_is_a_state_view_not_a_table_dump(camp):
    view = views.status_view(camp)
    assert view["id"] == "Stage5_Campaign_120526"
    assert view["title"] == "Stage 5" and view["objective"] == "Does the view hold?"
    assert view["counts"] == {"batch": 1, "sample": 2, "experiment": 2,
                              "datafile": 2, "result": 2}
    # The three numbers a person is actually waiting on.
    assert view["open_questions"] == {"unplaced": 1, "needs_review": 1,
                                      "planned": 1, "total": 3}
    assert view["progress"]["experiment"]["by_status"] == {"done": 1, "planned": 1}
    assert view["progress"]["sample"]["by_status"] == {"prepared": 2}


def test_status_carries_no_record_bodies(camp):
    """A status view is read at a glance and over HTTP: it must not grow with
    the campaign. The only rows in it are the recent-results strip."""
    view = views.status_view(camp)
    for key, value in view.items():
        if key == "recent_results":
            continue
        assert not (isinstance(value, list) and value and isinstance(value[0], dict)), key


def test_the_recent_strip_is_newest_first_and_bounded(camp):
    for i in range(12):
        camp.add(schema.RESULT, {"title": f"Later {i}", "kind": "table"})
    view = views.status_view(camp, recent=4)
    titles = [r["title"] for r in view["recent_results"]]
    assert len(titles) == 4
    created = [r["created"] for r in view["recent_results"]]
    assert created == sorted(created, reverse=True)


def test_the_folders_a_person_uses_are_reported(camp):
    (camp.root / store.NOTEBOOK_DIR / "drop.csv").write_text("x", encoding="utf-8")
    view = views.status_view(camp)
    assert view["folders"]["inbox"]["name"] == store.NOTEBOOK_DIR
    assert view["folders"]["inbox"]["files"] == 1
    assert view["folders"]["outputs"]["exists"] is True


def test_a_broken_notebook_does_not_break_the_status_view(camp, monkeypatch):
    monkeypatch.setattr(store.Campaign, "read_notebook",
                        lambda self: (_ for _ in ()).throw(OSError("gone")))
    assert views.status_view(camp)["notebook"]["exists"] is False


def test_status_is_json_serialisable(camp):
    json.dumps(views.status_view(camp))


# ── the question trays ────────────────────────────────────────────────────

def test_every_tray_row_carries_the_id_a_write_tool_takes(camp):
    view = views.questions_view(camp)
    assert view["total"] == 3
    assert view["unplaced"]["rows"][0]["id"] == camp.ids["orphan"]
    review = view["needs_review"]["rows"][0]
    assert review["note"] == "two wells unresolved"
    planned = view["planned"]["rows"][0]
    assert planned["kind"] == schema.EXPERIMENT and planned["note"] == "pH 3"


def test_a_tray_reports_its_total_beside_the_page_it_returned(camp):
    for i in range(8):
        camp.add(schema.DATAFILE, {"path": f"/d/{i}.csv", "kind": "raw"})
    view = views.questions_view(camp, limit=3)
    assert view["unplaced"]["total"] == 9 and len(view["unplaced"]["rows"]) == 3


def test_the_trays_are_exactly_the_stores_open_questions(camp):
    """The vocabulary names three trays and the store answers three; a fourth
    on either side would print with no words or go unprinted."""
    assert set(camp.open_questions()) == set(V.CAMPAIGN["trays"])


# ── browsing ──────────────────────────────────────────────────────────────

def test_browse_pages_in_document_order(camp):
    view = views.browse_view(camp, schema.SAMPLE, limit=1, offset=1)
    assert view["total"] == 2 and view["offset"] == 1
    assert [r["label"] for r in view["rows"]] == ["A2"]
    assert "label" in view["columns"] and view["table"] == "samples"


def test_browse_refuses_a_kind_that_is_not_one(camp):
    with pytest.raises(ValueError, match="not a campaign record kind"):
        views.browse_view(camp, "notebook")


@pytest.mark.parametrize("limit,offset", [(0, 0), (5, 99), (-1, -1)])
def test_browse_survives_a_surfaces_arithmetic(camp, limit, offset):
    view = views.browse_view(camp, schema.SAMPLE, limit=limit, offset=offset)
    assert view["total"] == 2 and isinstance(view["rows"], list)


# ── one record ────────────────────────────────────────────────────────────

def test_a_sample_shows_everything_measured_on_it(camp):
    view = views.record_view(camp, camp.ids["a1"])
    related = view["related"]
    assert view["kind"] == schema.SAMPLE
    assert related["batch"]["id"] == camp.ids["batch"]
    assert [e["id"] for e in related["experiments"]] == [camp.ids["exp"]]
    assert [d["id"] for d in related["datafiles"]] == [camp.ids["raw"]]
    assert [r["id"] for r in related["results"]] == [camp.ids["fig"]]


def test_a_result_shows_its_lineage_in_both_directions(camp):
    """Reading UP is what a derived_from list gives; reading DOWN — what was
    made from this — is the direction a person actually asks in."""
    view = views.record_view(camp, camp.ids["fig"])
    assert [r["id"] for r in view["related"]["derived_from"]] == [camp.ids["raw"]]
    assert [r["title"] for r in view["related"]["derives"]] == ["Onset table"]


def test_a_batch_shows_its_samples(camp):
    view = views.record_view(camp, camp.ids["batch"])
    assert sorted(s["label"] for s in view["related"]["samples"]) == ["A1", "A2"]


def test_an_id_that_names_nothing_is_none_not_an_error(camp):
    assert views.record_view(camp, "ZZZZZZZZ") is None


def test_a_hand_typed_id_still_opens_the_record(camp):
    """The store folds O/0 and I/1; the view must not defeat that by
    comparing the raw string."""
    typed = camp.ids["a1"].replace("0", "O").replace("1", "I").lower()
    assert views.record_view(camp, typed)["record"]["id"] == camp.ids["a1"]


# ── the notebook ──────────────────────────────────────────────────────────

def test_the_written_notebook_and_the_ingested_files_are_separate_things(camp):
    camp.add(schema.DATAFILE, {"path": "/uploads/Notebook/day1.txt", "kind": "report"})
    camp.write_notebook("# Monday\nPlate 1 looked cloudy.\n")
    view = views.notebook_view(camp)
    assert view["exists"] and "cloudy" in view["text"]
    assert [f["path"] for f in view["ingested"]] == ["/uploads/Notebook/day1.txt"]


def test_append_adds_a_day_without_resending_the_rest(camp):
    camp.write_notebook("Monday")
    camp.write_notebook("Tuesday", append=True)
    assert camp.read_notebook()["text"] == "Monday\nTuesday"


def test_a_notebook_over_the_limit_is_refused_with_a_reason(camp):
    with pytest.raises(store.CampaignError, match="notebook"):
        camp.write_notebook("x" * (store.MAX_NOTEBOOK_BYTES + 1))


def test_a_read_only_campaign_cannot_be_written_to(camp):
    reader = store.Campaign(camp.root, read_only=True)
    with pytest.raises(store.ReadOnlyCampaign):
        reader.write_notebook("no")
    assert views.notebook_view(reader)["read_only"] is True


def test_an_unwritten_notebook_is_the_normal_starting_state(camp):
    view = views.notebook_view(camp)
    assert view["exists"] is False and view["text"] == ""


# ── the query tables ──────────────────────────────────────────────────────

def test_tables_names_what_a_query_box_may_refer_to(camp):
    view = views.tables_view(camp)
    assert view["available"] and "samples" in view["tables"]


def test_an_index_that_cannot_be_built_turns_queries_off_rather_than_failing(camp, monkeypatch):
    from scilink.campaign import index
    monkeypatch.setattr(index, "tables",
                        lambda c: (_ for _ in ()).throw(RuntimeError("no sqlite")))
    view = views.tables_view(camp)
    assert view["available"] is False and "no sqlite" in view["error"]


# ── a session is a campaign ───────────────────────────────────────────────

def test_a_new_session_directory_is_created_as_a_campaign(tmp_path):
    from scilink.cli.shell import bootstrap

    session = bootstrap.new_session_dir("analyze", tmp_path)
    assert session.name.startswith("analysis_campaign_")
    assert store.exists(session)
    # And a child agent's directory finds it by looking up, which is what
    # every stage-4 hook does.
    assert store.find_campaign(session / "analysis" / "results") == session


def test_ensure_campaign_is_idempotent_and_keeps_the_records(tmp_path):
    first = store.ensure_campaign(tmp_path / "s")
    first.add(schema.SAMPLE, {"label": "A1"})
    again = store.ensure_campaign(tmp_path / "s")
    assert again.id == first.id and len(again.records(schema.SAMPLE)) == 1


def test_ensure_campaign_never_raises(tmp_path):
    """Creating a campaign is bookkeeping: it must not be the reason a
    session fails to start."""
    blocked = tmp_path / "file-not-a-dir"
    blocked.write_text("x", encoding="utf-8")
    assert store.ensure_campaign(blocked) is None


def test_a_session_named_the_old_way_is_still_listed_and_labelled(tmp_path):
    """The rename must not hide a session made before it. Discovery takes
    the legacy prefixes, and the label is read from the timestamp TAIL — a
    canonical prefix removed from a legacy name used to slice the label out
    of the middle of the folder name."""
    from scilink.ui.config import session_dir_candidates
    from scilink.ui.session_meta import timestamp_label

    for name in ("analysis_session_20261201_120000",
                 "analysis_campaign_20261205_110631",
                 "unrelated_20261201_000000"):
        (tmp_path / name).mkdir()
    found = [p.name for p in session_dir_candidates(tmp_path, "analyze")]
    assert found == ["analysis_campaign_20261205_110631",
                     "analysis_session_20261201_120000"]
    assert timestamp_label("analysis_session_20261201_120000",
                           "analysis_campaign") == "2026-12-01 12:00:00"
    assert timestamp_label("no-stamp-here", "analysis_campaign") == "no-stamp-here"


@pytest.mark.parametrize("name,expected", [
    ("analysis_campaign_20261205_104500", "analysis_campaign_20261205_104500"),
    ("CdSeNPs_ElectrodeFabrication_122526", "CdSeNPs_ElectrodeFabrication_122526"),
    ("my session (2)", "my_session_2"),
    ("2bad", "2bad"),
])
def test_a_folder_name_folds_onto_the_id_alphabet(name, expected):
    assert ids.as_campaign_id(name) == expected


@pytest.mark.parametrize("name", ["", "...", "a", None, "---"])
def test_a_name_with_nothing_usable_in_it_still_yields_an_id(name):
    assert ids.is_campaign_id(ids.as_campaign_id(name))


# ── the words ─────────────────────────────────────────────────────────────

def test_every_record_kind_has_words(camp):
    for kind in schema.KINDS:
        words = V.record_kind(kind)
        assert words["one"] and words["many"] and words["blurb"]
    assert set(V.CAMPAIGN["kinds"]) == set(schema.KINDS)


def test_every_status_the_schema_allows_has_a_label():
    allowed = {s for statuses in schema.STATUS.values() for s in statuses}
    assert allowed <= set(V.CAMPAIGN["statuses"])


def test_an_unknown_kind_or_tray_degrades_to_its_key():
    assert V.record_kind("gizmo")["one"] == "gizmo"
    assert V.record_kind_label("sample", 2) == "Samples"
    assert V.tray_words("gizmo")["title"] == "gizmo"


def test_the_campaign_words_travel_to_the_frontend():
    assert V.as_json()["campaign"]["kinds"]["sample"]["one"] == "Sample"


# ── the CLI prints the view ───────────────────────────────────────────────

def test_show_prints_the_views_own_numbers(camp, capsys):
    code, out = _run(["--root", str(camp.root), "show"], capsys)
    view = views.status_view(camp)
    assert code == 0
    assert view["id"] in out and view["title"] in out
    for kind in schema.KINDS:
        assert V.record_kind(kind)["many"] in out
    assert str(view["counts"]["sample"]) in out


def test_json_prints_the_view_verbatim(camp, capsys):
    code, out = _run(["--root", str(camp.root), "--json", "show"], capsys)
    assert code == 0
    printed = json.loads(out)
    live = views.status_view(camp)
    # `updated` moves when anything writes; everything else must match.
    printed.pop("updated", None), live.pop("updated", None)
    assert printed == live


@pytest.mark.parametrize("action,extra", [
    ("show", []), ("questions", []), ("browse", ["sample"]),
    ("notebook", []), ("tables", []),
])
def test_every_read_command_has_a_json_form(camp, capsys, action, extra):
    code, out = _run(["--root", str(camp.root), "--json", action, *extra], capsys)
    assert code == 0
    json.loads(out)


def test_get_prints_the_record_and_what_is_attached(camp, capsys):
    code, out = _run(["--root", str(camp.root), "get", camp.ids["a1"]], capsys)
    assert code == 0
    assert camp.ids["batch"] in out and camp.ids["exp"] in out


def test_an_unknown_id_is_an_error_exit(camp, capsys):
    code, _ = _run(["--root", str(camp.root), "get", "ZZZZZZZZ"], capsys)
    assert code == 1


def test_the_cli_finds_the_campaign_from_a_child_directory(camp, capsys):
    child = camp.root / "analysis" / "results"
    child.mkdir(parents=True)
    code, out = _run(["--root", str(child), "show"], capsys)
    assert code == 0 and camp.id in out


def test_no_campaign_says_how_to_make_one(tmp_path, capsys):
    code, out = _run(["--root", str(tmp_path), "show"], capsys)
    assert code == 1 and "campaign init" in out


def test_the_notebook_is_writable_from_the_terminal(camp, capsys, tmp_path):
    notes = tmp_path / "notes.md"
    notes.write_text("# Monday\nCloudy.\n", encoding="utf-8")
    code, out = _run(["--root", str(camp.root), "notebook", "--set", str(notes)], capsys)
    assert code == 0 and "Saved" in out
    assert camp.read_notebook()["text"] == "# Monday\nCloudy.\n"
    code, out = _run(["--root", str(camp.root), "notebook"], capsys)
    assert "Cloudy." in out


def test_set_writes_the_campaigns_own_title(camp, capsys):
    code, out = _run(["--root", str(camp.root), "set", "--title", "Renamed"], capsys)
    assert code == 0 and "Renamed" in out
    assert views.status_view(camp)["title"] == "Renamed"
    # Nothing to set is a refusal, not a silent no-op.
    code, _ = _run(["--root", str(camp.root), "set"], capsys)
    assert code == 1


def test_browse_reports_how_many_it_did_not_print(camp, capsys):
    code, out = _run(["--root", str(camp.root), "browse", "sample", "--limit", "1"], capsys)
    assert code == 0 and "1 more" in out and "--offset 1" in out
