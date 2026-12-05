"""Stage 6: the API over the views, and the notebook an agent may not write.

Two things are being held here, and they are the whole point of the stage:

**The endpoint returns the view, not a second answer.** Several tests compare
an HTTP body against the view function the CLI prints, field for field. If
someone later computes something in ``campaign_api.py`` that the views do not
know about, those fail.

**The notebook is the person's.** It is writable through this API and refused
by every write path on every agent's file tools. The guard is tested on all
three modes' tool files by source, because a guard in one of them is a guard
nowhere.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scilink.campaign import guard, schema, store, views              # noqa: E402
from scilink.server import campaign_api as capi                       # noqa: E402
from scilink.server.app import create_app                             # noqa: E402
from scilink.server.session_manager import WebSession                  # noqa: E402


def _campaign_in(root: Path):
    """A small campaign with one of everything and one of each tray."""
    c = store.init(root, "Stage6_Campaign_120526", title="Stage 6",
                   objective="Does the endpoint return the view?")
    batch = c.add(schema.BATCH, {"label": "Plate 1", "status": "prepared"})
    a1 = c.add(schema.SAMPLE, {"label": "A1", "batch_id": batch, "status": "prepared"})
    a2 = c.add(schema.SAMPLE, {"label": "A2", "batch_id": batch, "status": "prepared"})
    exp = c.add(schema.EXPERIMENT, {"title": "Turbidity screen",
                                    "sample_ids": [a1, a2], "status": "done"})
    raw = c.add(schema.DATAFILE, {"path": str(root / "plate1.csv"), "kind": "raw",
                                  "experiment_id": exp, "sample_ids": [a1, a2]})
    orphan = c.add(schema.DATAFILE, {"path": str(root / "unknown.csv"), "kind": "raw"})
    fig = c.add(schema.RESULT, {"title": "Signal heatmap", "kind": "figure",
                                "derived_from": [raw], "sample_ids": [a1],
                                "experiment_id": exp, "verdict": "pass"})
    c.add(schema.RESULT, {"title": "Onset table", "kind": "table",
                          "derived_from": [fig], "needs_review": True,
                          "review_note": "two wells unresolved"})
    c.add(schema.EXPERIMENT, {"title": "pH series", "status": "planned",
                              "source": "plan", "hypothesis": "pH 3",
                              "plan_iteration": 1})
    return c, {"batch": batch, "a1": a1, "a2": a2, "exp": exp, "raw": raw,
               "orphan": orphan, "fig": fig}


@pytest.fixture
def web(tmp_path):
    """A client, a live session, and that session's campaign."""
    root = tmp_path / "sessions"
    root.mkdir()
    app = create_app(root, serve_frontend=False)
    client = TestClient(app)
    sdir = root / "analysis_campaign_20261205_120000"
    sdir.mkdir()
    campaign, ids = _campaign_in(sdir)
    mgr = app.state.manager_for_user("default")
    mgr._sessions[sdir.name] = WebSession(
        id=sdir.name, session_dir=str(sdir), mode="analyze", model="m",
        autonomy="autonomous", agent=SimpleNamespace())
    return SimpleNamespace(client=client, app=app, id=sdir.name, dir=sdir,
                           campaign=campaign, ids=ids,
                           url=f"/api/v1/sessions/{sdir.name}/campaign")


# ── the endpoint returns the view ─────────────────────────────────────────

def test_the_snapshot_is_the_status_view(web):
    body = web.client.get(web.url).json()
    assert body["has_campaign"] is True
    live = views.status_view(web.campaign)
    for key, value in live.items():
        if key == "updated":            # moves whenever anything writes
            continue
        assert body[key] == value, key


def test_the_trays_are_the_questions_view(web):
    body = web.client.get(f"{web.url}/questions").json()
    assert body == views.questions_view(web.campaign)
    assert body["total"] == 3


def test_browse_is_the_browse_view_and_pages(web):
    body = web.client.get(f"{web.url}/records/sample?limit=1&offset=1").json()
    assert body == views.browse_view(web.campaign, "sample", limit=1, offset=1)
    assert [r["label"] for r in body["rows"]] == ["A2"]


def test_a_record_is_the_record_view(web):
    body = web.client.get(f"{web.url}/record/{web.ids['fig']}").json()
    assert body == views.record_view(web.campaign, web.ids["fig"])
    assert [r["title"] for r in body["related"]["derives"]] == ["Onset table"]


def test_the_notebook_is_the_notebook_view(web):
    assert web.client.get(f"{web.url}/notebook").json() == views.notebook_view(web.campaign)


# ── what the surface must not be able to do ───────────────────────────────

def test_a_session_with_no_campaign_is_answered_not_failed(web, tmp_path):
    """A session made before the campaign layer gets an offer, not a 404 —
    the panel would otherwise look broken on every old session."""
    mgr = web.app.state.manager_for_user("default")
    old = Path(mgr.session_root) / "analysis_session_20260101_090909"
    old.mkdir()
    mgr._sessions[old.name] = WebSession(
        id=old.name, session_dir=str(old), mode="analyze", model="m",
        autonomy="autonomous", agent=SimpleNamespace())
    body = web.client.get(f"/api/v1/sessions/{old.name}/campaign").json()
    assert body["has_campaign"] is False and "campaign init" in body["message"]
    # Everything else about that session 404s, which is honest.
    assert web.client.get(f"/api/v1/sessions/{old.name}/campaign/questions").status_code == 404
    # And it can be retrofitted.
    assert web.client.post(f"/api/v1/sessions/{old.name}/campaign",
                           json={"title": "Retrofit"}).json()["has_campaign"] is True


def test_an_unknown_session_is_404_before_any_campaign_work(web):
    assert web.client.get("/api/v1/sessions/nope/campaign").status_code == 404


def test_a_page_cannot_ask_for_the_whole_campaign(web):
    for i in range(3):
        web.campaign.add(schema.SAMPLE, {"label": f"B{i}"})
    body = web.client.get(f"{web.url}/records/sample?limit=100000").json()
    assert len(body["rows"]) <= capi.MAX_PAGE


def test_a_kind_that_is_not_one_is_400(web):
    assert web.client.get(f"{web.url}/records/notebook").status_code == 400


def test_a_missing_record_is_404(web):
    assert web.client.get(f"{web.url}/record/ZZZZZZZZ").status_code == 404


def test_only_a_select_reaches_the_index(web):
    ok = web.client.post(f"{web.url}/query",
                         json={"sql": "SELECT label FROM samples LIMIT 2"})
    assert ok.status_code == 200 and ok.json()["count"] == 2
    for sql in ("DELETE FROM samples", "PRAGMA table_info(samples)",
                "ATTACH DATABASE '/tmp/x' AS x", ""):
        assert web.client.post(f"{web.url}/query", json={"sql": sql}).status_code == 400


def test_an_ingest_source_outside_the_campaign_is_refused(web):
    r = web.client.post(f"{web.url}/ingest", json={"source": "/etc", "apply": False})
    assert r.status_code == 400 and "inside the campaign" in r.json()["detail"]


def test_a_half_edited_document_is_409_with_the_backup_named(web):
    web.campaign.path.write_text("{ truncated", encoding="utf-8")
    r = web.client.get(f"{web.url}/questions")
    assert r.status_code == 409 and ".bak" in r.json()["detail"]


# ── the trays are actionable ──────────────────────────────────────────────

def test_an_unplaced_file_can_be_placed_and_leaves_the_tray(web):
    before = web.client.get(f"{web.url}/questions").json()["unplaced"]["total"]
    r = web.client.post(f"{web.url}/link",
                        json={"record_id": web.ids["orphan"],
                              "to_id": web.ids["a1"], "field": "sample_ids"})
    assert r.status_code == 200
    body = r.json()
    assert body["record"]["sample_ids"] == [web.ids["a1"]]
    # The answer carries the new trays, so the panel needs no second request.
    assert body["questions"]["unplaced"]["total"] == before - 1


def test_a_review_can_be_cleared_and_the_flag_is_removed_not_falsified(web):
    row = web.client.get(f"{web.url}/questions").json()["needs_review"]["rows"][0]
    body = web.client.post(f"{web.url}/revise",
                           json={"record_id": row["id"],
                                 "changes": {"needs_review": None}}).json()
    assert "needs_review" not in body["record"]
    assert body["questions"]["needs_review"]["total"] == 0


def test_a_write_to_a_field_that_is_not_a_list_is_refused(web):
    r = web.client.post(f"{web.url}/link",
                        json={"record_id": web.ids["orphan"],
                              "to_id": web.ids["a1"], "field": "label"})
    assert r.status_code == 400 and "list-valued" in r.json()["detail"]


def test_an_empty_revision_is_refused(web):
    r = web.client.post(f"{web.url}/revise",
                        json={"record_id": web.ids["a1"], "changes": {}})
    assert r.status_code == 400


def test_the_campaigns_own_title_is_editable(web):
    body = web.client.patch(web.url, json={"title": "Renamed"}).json()
    assert body["title"] == "Renamed"
    assert web.client.patch(web.url, json={}).status_code == 400


# ── the inbox ─────────────────────────────────────────────────────────────

def test_a_preview_writes_nothing_and_an_apply_writes(web):
    inbox = web.dir / store.NOTEBOOK_DIR
    (inbox / "121026_Plate3_read1.csv").write_text(
        "sample,od450\nA1,0.21\nA2,0.44\n", encoding="utf-8")
    before = web.campaign.counts()

    preview = web.client.post(f"{web.url}/ingest", json={"apply": False}).json()
    assert preview["summary"]["data"] == 1
    assert web.campaign.counts() == before, "a preview must write nothing"

    applied = web.client.post(f"{web.url}/ingest", json={"apply": True}).json()
    assert applied["written"]["datafile"] == 1
    assert applied["snapshot"]["counts"]["datafile"] == before[schema.DATAFILE] + 1

    again = web.client.post(f"{web.url}/ingest", json={"apply": True}).json()
    assert again["written"]["datafile"] == 0 and again["written"]["skipped"] == 1


# ── the notebook: this surface writes it, no agent does ───────────────────

def test_the_notebook_is_writable_here(web):
    body = web.client.put(f"{web.url}/notebook",
                          json={"text": "# Monday\nCloudy.\n"}).json()
    assert body["exists"] and "Cloudy" in body["text"]
    added = web.client.put(f"{web.url}/notebook",
                           json={"text": "## Tuesday\n", "append": True}).json()
    assert "Monday" in added["text"] and "Tuesday" in added["text"]


def test_a_notebook_over_the_limit_is_refused_with_a_reason(web):
    r = web.client.put(f"{web.url}/notebook",
                       json={"text": "x" * (store.MAX_NOTEBOOK_BYTES + 1)})
    assert r.status_code == 400 and store.NOTEBOOK_DIR in r.json()["detail"]


@pytest.mark.parametrize("name", [store.NOTEBOOK_FILE, store.CAMPAIGN_FILE,
                                  f"/a/b/{store.NOTEBOOK_FILE}"])
def test_the_guard_refuses_a_campaign_owned_file(name):
    refusal = json.loads(guard.write_refusal(name))
    assert refusal["status"] == "declined" and refusal["message"]
    assert guard.is_campaign_owned(name)


@pytest.mark.parametrize("name", ["notes.md", "plan.json", "", None,
                                  "my_notebook.md", "notebook.txt"])
def test_the_guard_leaves_every_other_file_alone(name):
    assert guard.write_refusal(name) is None


def test_the_notebook_refusal_says_what_to_do_instead():
    message = json.loads(guard.write_refusal(store.NOTEBOOK_FILE))["message"]
    assert "campaign_register" in message
    # The REASON, not just the rule: this is what keeps a future author from
    # "fixing" the guard by adding a notebook tool.
    assert "nobody wrote" in message


def test_every_mode_that_can_write_a_file_consults_the_guard():
    """A guard in one orchestrator is a guard nowhere: a person works in
    analyze and plan and simulate, and the notebook is theirs in all three."""
    root = Path(__file__).resolve().parents[1] / "scilink" / "agents"
    files = {
        "analyze": root / "exp_agents" / "analysis_orchestrator_tools.py",
        "simulate": root / "sim_agents" / "simulation_orchestrator_tools.py",
        "plan": root / "planning_agents" / "orchestrator_tools.py",
    }
    for mode, path in files.items():
        source = path.read_text(encoding="utf-8")
        writers = [name for name in ("save_file", "append_file", "edit_file",
                                     "rename_file") if f"def {name}(" in source]
        assert writers, f"{mode}: no file-writing tools found — did they move?"
        # The planning orchestrator routes every writer through one seam; the
        # other two call the guard in each.
        guarded = (source.count("_campaign_write_refusal(")
                   + source.count("_state_backed_refusal("))
        assert guarded >= len(writers), (
            f"{mode}: {len(writers)} write tools, {guarded} guard calls")
        assert ("campaign.guard" in source or "campaign_write_refusal" in source
                or "_state_backed_refusal" in source), mode


def test_the_planning_seam_delegates_to_the_shared_guard():
    """It used to carry its own campaign.json message; two copies of a rule
    is how the notebook ends up writable in one mode."""
    import inspect

    from scilink.agents.planning_agents.orchestrator_tools import \
        OrchestratorTools as T
    source = inspect.getsource(T._state_backed_refusal)
    assert "campaign.guard" in source
    # It no longer carries a campaign refusal MESSAGE of its own — the one
    # in guard.py names the tools to use instead.
    assert "campaign_register" not in source
    assert guard.write_refusal(store.CAMPAIGN_FILE) is not None


# ── the words the panel shows ─────────────────────────────────────────────

def test_the_panel_has_words_for_everything_it_renders():
    from scilink.ui import vocabulary as V

    C = V.CAMPAIGN
    for key in ("name", "emoji", "blurb", "kinds", "statuses", "trays",
                "questions_empty", "no_campaign", "notebook", "folders", "query"):
        assert C[key], key
    for key in ("title", "blurb", "placeholder", "save", "saved", "empty",
                "truncated"):
        assert C["notebook"][key], key
    for key in ("title", "placeholder", "blurb", "unavailable", "no_rows"):
        assert C["query"][key], key
    assert set(C["folders"]) == {"inbox", "outputs"}


def test_the_frontend_bundle_has_the_campaign_words():
    """The panel reads VOCAB.campaign; a stale export would render blanks."""
    ts = Path(__file__).resolve().parents[1] / "webui" / "src" / "vocabulary.ts"
    text = ts.read_text(encoding="utf-8")
    start = text.index("export const VOCAB = ") + len("export const VOCAB = ")
    vocab = json.loads(text[start:text.rindex(" as const;")])
    from scilink.ui import vocabulary as V
    assert vocab["campaign"] == V.as_json()["campaign"]
