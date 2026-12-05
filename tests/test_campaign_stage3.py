"""Stage 3 of the campaign layer: run-record adoption and the agent tools.

What these tests hold onto, in the order the proposal argues it:

- A run record places its outputs where a path cannot: the samples come down
  the lineage from the inputs the run declared.
- A failed run is not a result, and adopting twice adds nothing.
- The agent surface never raises and never writes through the query tool.
- A session without a campaign is unchanged — no tools, no manifest fields.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scilink.campaign import runs, schema, store, tools           # noqa: E402
from scilink.campaign.index import QueryRefused                   # noqa: E402


# ── fixtures ──────────────────────────────────────────────────────────────

@pytest.fixture
def campaign(tmp_path):
    return store.init(tmp_path / "camp", "Test_Campaign_120526", title="Test")


@pytest.fixture
def plate(campaign):
    """One ingested plate: a batch, three samples, an experiment, a raw file."""
    root = campaign.root
    batch = campaign.add(schema.BATCH, {"label": "120126_Run", "status": "prepared"})
    samples = campaign.add_many(schema.SAMPLE, [
        {"label": w, "batch_id": batch, "status": "prepared"} for w in ("A1", "A2", "A3")])
    experiment = campaign.add(schema.EXPERIMENT, {
        "title": "Run (120126)", "status": "done", "sample_ids": samples})
    raw = root / "notebook" / "120126_Run.skax"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(b"not really a zip")
    datafile = campaign.add(schema.DATAFILE, {
        "path": "notebook/120126_Run.skax", "kind": "raw",
        "sample_ids": samples, "experiment_id": experiment, "source": "ingest"})
    return {"batch": batch, "samples": samples, "experiment": experiment,
            "datafile": datafile, "raw": raw}


def _run(root, analysis_id, sources, products, *, status="success",
         derived_from=None, verdict="pass"):
    """A run record shaped like the orchestrator's own ``analysis_results``."""
    out = Path(root) / "analysis" / "results" / analysis_id
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, description in products:
        (out / name).write_text("x", encoding="utf-8")
        written.append({"path": str(out / name), "description": description,
                        "size_bytes": 1})
    return {
        "analysis_id": analysis_id,
        "timestamp": "2026-12-01T10:00:00",
        "data_path": str(sources[0]) if sources else None,
        "agent_id": "derive", "agent_name": "OutputDerivation",
        "status": status,
        "output_directory": str(out),
        "derived_from": derived_from,
        "sources": [str(s) for s in sources],
        "full_result": {"status": status, "products": written,
                        "verification": {"verdict": verdict},
                        "script_path": str(out / "scripts" / "derive_script.py")},
    }


# ── adoption: the link a path cannot give ─────────────────────────────────

def test_products_become_results_carrying_the_inputs_samples(campaign, plate):
    record = _run(campaign.root, "run_001", [plate["raw"]],
                  [("slopes.csv", "per-well slope"), ("fit.png", "fit plot")])
    report = runs.adopt(campaign, [record])

    assert report["adopted"] == 1 and report["results"] == 2
    results = campaign.records(schema.RESULT)
    assert {r["kind"] for r in results} == {"table", "figure"}
    for result in results:
        # The samples came down the lineage, not off the path: nothing in
        # analysis/results/run_001/slopes.csv names a well.
        assert sorted(result["sample_ids"]) == sorted(plate["samples"])
        assert result["experiment_id"] == plate["experiment"]
        assert result["derived_from"] == [plate["datafile"]]
        assert result["analysis_id"] == "run_001"
        assert result["verdict"] == "pass"
        assert result["script"].endswith("derive_script.py")
        assert result["source"] == "agent"


def test_titles_and_paths_come_from_the_product(campaign, plate):
    runs.adopt(campaign, [_run(campaign.root, "run_001", [plate["raw"]],
                               [("slopes.csv", "per-well slope")])])
    result = campaign.records(schema.RESULT)[0]
    assert result["title"] == "per-well slope"
    assert result["path"] == "analysis/results/run_001/slopes.csv"


def test_a_product_with_no_description_falls_back_to_its_filename(campaign, plate):
    record = _run(campaign.root, "run_001", [plate["raw"]], [])
    out = Path(record["output_directory"])
    (out / "summary.md").write_text("x", encoding="utf-8")
    record["full_result"]["products"] = [{"path": str(out / "summary.md")}]
    runs.adopt(campaign, [record])
    assert campaign.records(schema.RESULT)[0]["title"] == "summary.md"


def test_a_failed_run_is_counted_not_adopted(campaign, plate):
    report = runs.adopt(campaign, [
        _run(campaign.root, "run_001", [plate["raw"]], [("a.csv", "a")],
             status="error")])
    assert report == dict(report, adopted=0, results=0, skipped_failed=1)
    assert campaign.records(schema.RESULT) == []


def test_a_run_its_own_verifier_failed_is_not_adopted(campaign, plate):
    report = runs.adopt(campaign, [
        _run(campaign.root, "run_001", [plate["raw"]], [("a.csv", "a")],
             verdict="fail")])
    assert report["skipped_failed"] == 1


def test_include_failed_takes_them_when_asked(campaign, plate):
    report = runs.adopt(campaign, [
        _run(campaign.root, "run_001", [plate["raw"]], [("a.csv", "a")],
             status="error")], include_failed=True)
    assert report["results"] == 1


def test_a_successful_run_with_no_products_is_named(campaign, plate):
    report = runs.adopt(campaign, [_run(campaign.root, "run_001", [plate["raw"]], [])])
    assert report["no_products"] == ["run_001"]
    assert report["results"] == 0


def test_adopting_twice_adds_nothing(campaign, plate):
    record = _run(campaign.root, "run_001", [plate["raw"]], [("a.csv", "a")])
    runs.adopt(campaign, [record])
    second = runs.adopt(campaign, [record])
    assert second["results"] == 0 and second["skipped_existing"] == 1
    assert len(campaign.records(schema.RESULT)) == 1


def test_a_second_run_over_the_first_inherits_through_the_chain(campaign, plate):
    first = _run(campaign.root, "run_001", [plate["raw"]], [("a.csv", "a")])
    # How a real derivation names what it continued: the parent's analysis_id
    # plus its output DIRECTORY as a source.
    second = _run(campaign.root, "run_002", [first["output_directory"]],
                  [("b.png", "b")], derived_from="run_001")
    report = runs.adopt(campaign, [first, second])

    assert report["adopted"] == 2 and not report["unresolved_inputs"]
    later = next(r for r in campaign.records(schema.RESULT) if r["analysis_id"] == "run_002")
    earlier = next(r for r in campaign.records(schema.RESULT) if r["analysis_id"] == "run_001")
    # Both ways in resolve to the same parent row, and it is named once.
    assert later["derived_from"] == [earlier["id"]]
    assert sorted(later["sample_ids"]) == sorted(plate["samples"])


def test_a_source_file_inside_a_prior_runs_directory_resolves(campaign, plate):
    first = _run(campaign.root, "run_001", [plate["raw"]], [("a.csv", "a")])
    inside = Path(first["output_directory"]) / "untracked.json"
    second = _run(campaign.root, "run_002", [inside], [("b.png", "b")])
    report = runs.adopt(campaign, [first, second])
    assert not report["unresolved_inputs"]
    later = next(r for r in campaign.records(schema.RESULT) if r["analysis_id"] == "run_002")
    assert len(later["derived_from"]) == 1


def test_an_input_nothing_knows_is_reported_not_guessed(campaign, plate):
    record = _run(campaign.root, "run_001", [campaign.root / "stray" / "x.csv"],
                  [("a.csv", "a")])
    report = runs.adopt(campaign, [record])
    assert report["unresolved_inputs"] == ["stray/x.csv"]
    # Adopted anyway: the product exists and is worth recording without a
    # link, which is what needs_review / open_questions are for.
    assert report["results"] == 1
    assert campaign.records(schema.RESULT)[0].get("derived_from") is None


def test_too_many_samples_behind_a_result_leaves_the_link_to_lineage(campaign, plate):
    record = _run(campaign.root, "run_001", [plate["raw"]], [("a.csv", "a")])
    report = runs.adopt(campaign, [record], max_inherited_samples=2)
    assert report["results"] == 1
    result = campaign.records(schema.RESULT)[0]
    assert result.get("sample_ids") is None
    assert result["derived_from"] == [plate["datafile"]]     # still reachable
    assert "3 samples behind this result" in result["review_note"]


def test_a_run_over_two_experiments_belongs_to_neither(campaign, plate):
    other_batch = campaign.add(schema.BATCH, {"label": "120226_Run"})
    other_sample = campaign.add(schema.SAMPLE, {"label": "A1", "batch_id": other_batch})
    other_experiment = campaign.add(schema.EXPERIMENT, {
        "title": "Other (120226)", "sample_ids": [other_sample]})
    second_raw = campaign.root / "notebook" / "120226_Run.skax"
    second_raw.write_bytes(b"x")
    campaign.add(schema.DATAFILE, {"path": "notebook/120226_Run.skax",
                                   "sample_ids": [other_sample],
                                   "experiment_id": other_experiment})
    record = _run(campaign.root, "run_001", [plate["raw"], second_raw],
                  [("a.csv", "a")])
    runs.adopt(campaign, [record])
    result = campaign.records(schema.RESULT)[0]
    assert result.get("experiment_id") is None
    assert len(result["sample_ids"]) == 4


def test_kinds_are_read_from_the_suffix(campaign, plate):
    record = _run(campaign.root, "run_001", [plate["raw"]], [
        ("t.csv", "t"), ("f.png", "f"), ("r.md", "r"), ("m.pt", "m"), ("x.json", "x")])
    runs.adopt(campaign, [record])
    got = {Path(r["path"]).suffix: r["kind"] for r in campaign.records(schema.RESULT)}
    assert got == {".csv": "table", ".png": "figure", ".md": "report",
                   ".pt": "model", ".json": "other"}
    assert all(k in schema.RESULT_KIND for k in got.values())


def test_no_runs_is_not_an_error(campaign):
    assert runs.adopt(campaign, [])["runs"] == 0


# ── reading a checkpoint ──────────────────────────────────────────────────

def test_from_checkpoint_reads_the_run_records(tmp_path):
    path = tmp_path / "checkpoint.json"
    path.write_text(json.dumps({"analysis_results": [{"analysis_id": "a"}, "junk"],
                                "message_count": 3}), encoding="utf-8")
    assert runs.from_checkpoint(path) == [{"analysis_id": "a"}]


@pytest.mark.parametrize("content", ["not json", json.dumps({"analysis_results": 5}),
                                     json.dumps({})])
def test_from_checkpoint_tolerates_anything(tmp_path, content):
    path = tmp_path / "checkpoint.json"
    path.write_text(content, encoding="utf-8")
    assert runs.from_checkpoint(path) == []


def test_from_checkpoint_of_a_missing_file(tmp_path):
    assert runs.from_checkpoint(tmp_path / "nope.json") == []


# ── a finished artifact ───────────────────────────────────────────────────

def test_register_artifact_is_idempotent_by_path(campaign):
    path = campaign.root / "outputs" / "report.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("x", encoding="utf-8")
    first = runs.register_artifact(campaign, path, "The report")
    second = runs.register_artifact(campaign, path, "The report again")
    assert first == second
    assert len(campaign.records(schema.RESULT)) == 1
    assert campaign.records(schema.RESULT)[0]["title"] == "The report"


def test_register_artifact_refuses_quietly(campaign):
    # A dangling experiment_id would fail validation; the tool that wrote the
    # file has already done its work, so this returns None instead of raising.
    path = campaign.root / "outputs" / "report.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("x", encoding="utf-8")
    assert runs.register_artifact(campaign, path, "r", experiment_id="ZZZZZZZZ") is None


# ── the agent surface ─────────────────────────────────────────────────────

def test_the_surface_is_five_tools_in_the_registries_shape(campaign):
    specs = tools.build(campaign)
    assert [s.name for s in specs] == [
        "campaign_overview", "campaign_find", "campaign_register",
        "campaign_link", "campaign_revise"]
    for spec in specs:
        assert callable(spec.func) and spec.description
        assert isinstance(spec.parameters, dict)
        for name, declared in spec.parameters.items():
            assert declared["type"] in ("string", "integer", "number",
                                        "boolean", "array", "object"), name
            assert declared.get("description"), name
        assert set(spec.required) <= set(spec.parameters)


def test_overview_orients_without_the_document(campaign, plate):
    text = tools.CampaignToolSurface(campaign).campaign_overview()
    assert "3 samples" in text and "1 batches" in text
    assert "samples(" in text and "datafiles_sample_ids(" in text   # the columns
    assert "A1" not in text                                         # not the rows


def test_find_answers_a_join(campaign, plate):
    runs.adopt(campaign, [_run(campaign.root, "run_001", [plate["raw"]],
                               [("a.csv", "a")])])
    surface = tools.CampaignToolSurface(campaign)
    text = surface.campaign_find(
        "SELECT s.label FROM samples s JOIN results_sample_ids rs "
        "ON rs.ref_id = s.id ORDER BY s.label")
    assert json.loads(text) == [{"label": "A1"}, {"label": "A2"}, {"label": "A3"}]


def test_find_refuses_a_write_in_words(campaign):
    text = tools.CampaignToolSurface(campaign).campaign_find(
        "DELETE FROM samples")
    assert text.startswith("Query refused")
    with pytest.raises(QueryRefused):               # the layer below still raises
        from scilink.campaign import index
        index.query(campaign, "DELETE FROM samples")


def test_find_reports_a_broken_query_as_text(campaign):
    text = tools.CampaignToolSurface(campaign).campaign_find("SELECT * FROM nope")
    assert "failed" in text and "campaign_overview" in text


def test_find_caps_its_rows_and_says_so(campaign):
    campaign.add_many(schema.SAMPLE, [{"label": f"S{i}"} for i in range(10)])
    text = tools.CampaignToolSurface(campaign).campaign_find(
        "SELECT label FROM samples", limit=4)
    assert text.count('"label"') == 4
    assert "the limit is 4" in text


def test_find_cap_cannot_be_raised_past_the_ceiling(campaign):
    campaign.add_many(schema.SAMPLE, [{"label": f"S{i}"} for i in range(5)])
    text = tools.CampaignToolSurface(campaign).campaign_find(
        "SELECT label FROM samples", limit=10_000)
    assert text.count('"label"') == 5       # not an error; just not unbounded


def test_register_accepts_a_json_string_or_a_dict(campaign):
    surface = tools.CampaignToolSurface(campaign)
    assert "Registered batch" in surface.campaign_register("batch", '{"label": "B1"}')
    assert "Registered batch" in surface.campaign_register("batch", {"label": "B2"})
    assert len(campaign.records(schema.BATCH)) == 2


def test_register_says_what_is_wrong_instead_of_raising(campaign):
    surface = tools.CampaignToolSurface(campaign)
    assert "not valid JSON" in surface.campaign_register("batch", "{nope}")
    assert "names no batch" in surface.campaign_register(
        "sample", '{"label": "A1", "batch_id": "ZZZZZZZZ"}')
    assert "missing label" in surface.campaign_register("batch", "{}")
    assert "not a campaign record kind" in surface.campaign_register("widget", "{}")
    assert campaign.counts() == {k: 0 for k in schema.KINDS}


def test_link_and_revise(campaign, plate):
    surface = tools.CampaignToolSurface(campaign)
    extra = campaign.add(schema.SAMPLE, {"label": "A4", "batch_id": plate["batch"]})
    assert "4 id(s)" in surface.campaign_link(plate["experiment"], extra, "sample_ids")
    assert "4 id(s)" in surface.campaign_link(plate["experiment"], extra, "sample_ids")
    assert "Updated sample" in surface.campaign_revise(extra, '{"status": "consumed"}')
    assert campaign.get(extra)["status"] == "consumed"


def test_revise_clears_a_review_with_null(campaign):
    flagged = campaign.add(schema.DATAFILE, {
        "path": "a.csv", "needs_review": True, "review_note": "which sample?"})
    surface = tools.CampaignToolSurface(campaign)
    surface.campaign_revise(flagged, '{"needs_review": null, "review_note": null}')
    assert "needs_review" not in campaign.get(flagged)
    assert campaign.open_questions()["needs_review"] == []


def test_link_refuses_a_field_that_is_not_a_list(campaign, plate):
    text = tools.CampaignToolSurface(campaign).campaign_link(
        plate["samples"][0], plate["batch"], "batch_id")
    assert "is not a list of ids" in text


def test_every_write_tool_refuses_a_read_only_campaign(campaign, plate):
    surface = tools.CampaignToolSurface(store.open_campaign(campaign.root, read_only=True))
    for text in (surface.campaign_register("batch", '{"label": "B"}'),
                 surface.campaign_link(plate["experiment"], plate["samples"][0],
                                       "sample_ids"),
                 surface.campaign_revise(plate["batch"], '{"status": "abandoned"}')):
        assert "writes only its own campaign" in text
    # Reads still work: that is the whole point of a read-only campaign.
    assert "3 samples" in surface.campaign_overview()


# ── registration on an orchestrator ───────────────────────────────────────

class _Registry:
    """What all four tool registries look like from here."""

    def __init__(self):
        self.functions_map = {}
        self.openai_schemas = []

    def _register_tool(self, func, name, description, parameters, required=None):
        self.functions_map[name] = func
        self.openai_schemas.append({"type": "function", "function": {
            "name": name, "description": description,
            "parameters": {"type": "object", "properties": parameters,
                           "required": required or []}}})


def test_all_four_registries_take_the_call_this_makes():
    """The registration is duck-typed on a signature, so pin the signature.

    There is deliberately no base class (CLAUDE.md, "Why no
    BaseChatOrchestrator refactor"), so the only thing holding the four
    ``_register_tool`` methods together is that they agree. If one drifts,
    this fails here rather than costing a session its campaign tools.
    """
    import inspect

    from scilink.agents.exp_agents.analysis_orchestrator_tools import (
        AnalysisOrchestratorTools)
    from scilink.agents.meta_agent.meta_orchestrator_tools import MetaOrchestratorTools
    from scilink.agents.planning_agents.orchestrator_tools import OrchestratorTools
    from scilink.agents.sim_agents.simulation_orchestrator_tools import (
        SimulationOrchestratorTools)

    for cls in (AnalysisOrchestratorTools, MetaOrchestratorTools,
                OrchestratorTools, SimulationOrchestratorTools):
        parameters = inspect.signature(cls._register_tool).parameters
        assert list(parameters)[1:] == [
            "func", "name", "description", "parameters", "required"], cls.__name__
        assert parameters["required"].default is None, cls.__name__


def test_registration_finds_the_campaign_above_a_childs_directory(campaign):
    child = campaign.root / "analysis" / "results"
    child.mkdir(parents=True)
    registry = _Registry()
    names = tools.register_campaign_tools(registry._register_tool, child)
    assert names == [s.name for s in tools.build(campaign)]
    assert set(registry.functions_map) == set(names)
    assert len(registry.openai_schemas) == 5


def test_registration_stops_at_the_bounded_depth(campaign):
    deep = campaign.root.joinpath(*["d"] * 6)
    deep.mkdir(parents=True)
    assert tools.register_campaign_tools(_Registry()._register_tool, deep) == []


@pytest.mark.parametrize("root", [None, "", "/nonexistent-campaign-root"])
def test_a_session_without_a_campaign_gets_no_tools(root):
    registry = _Registry()
    assert tools.register_campaign_tools(registry._register_tool, root) == []
    assert registry.functions_map == {}


def test_an_index_built_for_a_different_schema_is_rebuilt(campaign, plate):
    """A record kind gaining a field makes an existing index wrong under a
    document that never moved, so the projection is fingerprinted."""
    from scilink.campaign import index

    index.build(campaign)
    stamp_before = index.index_path(campaign.root).stat().st_mtime_ns
    original = schema.FIELDS[schema.RESULT]
    schema.FIELDS[schema.RESULT] = original + (("provisional_extra", str, False),)
    try:
        rows = index.query(campaign, "SELECT provisional_extra FROM results")
    finally:
        schema.FIELDS[schema.RESULT] = original
    assert rows == []                   # the column exists, so it rebuilt
    assert index.index_path(campaign.root).stat().st_mtime_ns != stamp_before
    # ... and it rebuilds back when the schema returns to what it was.
    assert "script" in index.tables(campaign)["results"]


def test_a_broken_campaign_costs_the_tools_and_nothing_else(campaign):
    campaign.path.write_text("{ truncated", encoding="utf-8")
    registry = _Registry()
    assert tools.register_campaign_tools(registry._register_tool, campaign.root) == []


# ── record_deliverable ────────────────────────────────────────────────────

def _deliverables(base_dir):
    path = Path(base_dir) / "deliverables.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def test_a_deliverable_becomes_a_campaign_result(campaign, plate):
    from scilink.agents.planning_agents.user_interface import record_deliverable
    path = campaign.root / "outputs" / "white_paper.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("x", encoding="utf-8")

    record_deliverable(campaign.root, path, "White paper", deliverable=True,
                       sample_ids=plate["samples"], experiment_id=plate["experiment"])

    entry = _deliverables(campaign.root)[0]
    result = campaign.get(entry["campaign_result"])
    assert result["title"] == "White paper" and result["kind"] == "report"
    assert sorted(result["sample_ids"]) == sorted(plate["samples"])
    assert result["experiment_id"] == plate["experiment"]


def test_an_unmarked_artifact_stays_manifest_only(campaign):
    from scilink.agents.planning_agents.user_interface import record_deliverable
    path = campaign.root / "outputs" / "plan_preview.html"
    path.parent.mkdir(exist_ok=True)
    path.write_text("x", encoding="utf-8")
    record_deliverable(campaign.root, path, "Preview")
    assert "campaign_result" not in _deliverables(campaign.root)[0]
    assert campaign.records(schema.RESULT) == []


def test_recording_the_same_deliverable_twice_keeps_one_row(campaign):
    from scilink.agents.planning_agents.user_interface import record_deliverable
    path = campaign.root / "outputs" / "white_paper.md"
    path.parent.mkdir(exist_ok=True)
    path.write_text("x", encoding="utf-8")
    record_deliverable(campaign.root, path, "White paper", deliverable=True)
    record_deliverable(campaign.root, path, "White paper", deliverable=True)
    assert len(_deliverables(campaign.root)) == 1
    assert len(campaign.records(schema.RESULT)) == 1


def test_without_a_campaign_the_manifest_is_exactly_what_it_was(tmp_path):
    from scilink.agents.planning_agents.user_interface import record_deliverable
    path = tmp_path / "white_paper.md"
    path.write_text("x", encoding="utf-8")
    record_deliverable(tmp_path, path, "White paper", deliverable=True)
    assert _deliverables(tmp_path) == [
        {"path": str(path.resolve()), "title": "White paper", "deliverable": True}]
