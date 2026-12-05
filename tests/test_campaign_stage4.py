"""Stage 4: adoption without a CLI, planned rows, and a shorter prompt.

Three hooks, one shape each: the caller hands over what it already has, the
campaign is found above the caller's directory, and a session without a
campaign is left exactly as it was. That last property is what every "no
campaign" test below is for — it is the whole reason these hooks are safe to
put on a load-bearing path.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scilink.agents.meta_agent.turn_result import (FILES_IN_SUMMARY,      # noqa: E402
                                                   campaign_backed_files)
from scilink.agents.planning_agents.parser_utils import plan_experiments   # noqa: E402
from scilink.campaign import plans, runs, schema, store                    # noqa: E402


@pytest.fixture
def campaign(tmp_path):
    return store.init(tmp_path / "camp", "Stage4_Campaign_120526")


def _run(root, analysis_id, sources, products):
    out = Path(root) / "analysis" / "results" / analysis_id
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, description in products:
        (out / name).write_text("x", encoding="utf-8")
        written.append({"path": str(out / name), "description": description})
    return {"analysis_id": analysis_id, "status": "success",
            "data_path": str(sources[0]) if sources else None,
            "output_directory": str(out),
            "sources": [str(s) for s in sources],
            "full_result": {"status": "success", "products": written,
                            "verification": {"verdict": "pass"}}}


# ── adoption from a session directory ─────────────────────────────────────

def test_a_child_directory_finds_the_sessions_campaign(campaign):
    """The hook is called with the CHILD's directory (<session>/analysis),
    which is not where campaign.json lives."""
    child = campaign.root / "analysis"
    child.mkdir(exist_ok=True)
    report = runs.adopt_into_session(
        child, [_run(campaign.root, "run_001", [], [("a.csv", "a")])])
    assert report["results"] == 1
    assert report["ids"] == [campaign.records(schema.RESULT)[0]["id"]]


def test_the_ids_are_returned_in_the_order_written(campaign):
    report = runs.adopt_into_session(campaign.root, [
        _run(campaign.root, "run_001", [], [("a.csv", "a"), ("b.png", "b")]),
        _run(campaign.root, "run_002", [], [("c.md", "c")])])
    assert report["ids"] == [r["id"] for r in campaign.records(schema.RESULT)]
    assert len(report["ids"]) == 3


def test_no_campaign_means_no_report_and_no_write(tmp_path):
    assert runs.adopt_into_session(tmp_path, [
        _run(tmp_path, "run_001", [], [("a.csv", "a")])]) is None
    assert not list(tmp_path.glob("campaign.json"))


def test_adoption_never_raises_at_the_hook(campaign):
    campaign.path.write_text("{ truncated", encoding="utf-8")
    assert runs.adopt_into_session(campaign.root, [{"analysis_id": "x"}]) is None


# ── an approved plan's planned rows ───────────────────────────────────────

def test_an_approved_plans_experiments_become_planned_rows(campaign):
    written = plans.register_planned(campaign.root, [
        {"title": "Dy/Nd co-precipitation screen", "hypothesis": "DBP is selective"},
        {"title": "pH series", "hypothesis": "yield peaks near pH 3"}], iteration=2)
    assert len(written["ids"]) == 2

    rows = campaign.records(schema.EXPERIMENT)
    assert [r["status"] for r in rows] == ["planned", "planned"]
    assert [r["source"] for r in rows] == ["plan", "plan"]
    assert [r["plan_iteration"] for r in rows] == [2, 2]
    assert rows[0]["hypothesis"] == "DBP is selective"
    # Waiting to be RUN, not waiting to be checked.
    assert not any(r.get("needs_review") for r in rows)
    questions = campaign.open_questions()
    assert len(questions["planned"]) == 2 and questions["needs_review"] == []


def test_re_approving_the_same_iteration_adds_nothing(campaign):
    entries = [{"title": "pH series", "hypothesis": "h"}]
    plans.register_planned(campaign.root, entries, iteration=1)
    again = plans.register_planned(campaign.root, entries, iteration=1)
    assert again["ids"] == [] and again["skipped_existing"] == 1
    assert len(campaign.records(schema.EXPERIMENT)) == 1


def test_a_later_iteration_adds_only_what_it_introduced(campaign):
    plans.register_planned(campaign.root, [{"title": "pH series"}], iteration=1)
    second = plans.register_planned(
        campaign.root, [{"title": "pH series"}, {"title": "Temperature series"}],
        iteration=2)
    # The refined plan still carries the old experiment, and that is a second
    # iteration of it rather than a duplicate: the pair (title, iteration) is
    # the key, so both rows are real and distinguishable.
    assert len(second["ids"]) == 2
    titles = [r["title"] for r in campaign.records(schema.EXPERIMENT)]
    assert titles == ["pH series", "pH series", "Temperature series"]
    assert [r["plan_iteration"] for r in campaign.records(schema.EXPERIMENT)] == [1, 2, 2]


def test_a_plan_mints_no_samples_and_no_batch(campaign):
    plans.register_planned(campaign.root, [{"title": "pH series"}], iteration=1)
    counts = campaign.counts()
    assert counts[schema.BATCH] == 0 and counts[schema.SAMPLE] == 0


def test_an_untitled_experiment_is_skipped_not_invented(campaign):
    written = plans.register_planned(campaign.root, [
        {"hypothesis": "no name"}, {"title": "   "}, {"title": "Real"}], iteration=1)
    assert len(written["ids"]) == 1 and written["skipped_existing"] == 2
    assert [r["title"] for r in campaign.records(schema.EXPERIMENT)] == ["Real"]


def test_a_long_title_is_truncated_not_refused(campaign):
    written = plans.register_planned(
        campaign.root, [{"title": "x" * 900}], iteration=1)
    assert len(written["ids"]) == 1
    assert len(campaign.records(schema.EXPERIMENT)[0]["title"]) == plans.MAX_TITLE


@pytest.mark.parametrize("entries", [[], None, ["string"], [None]])
def test_nothing_to_register_is_not_an_error(campaign, entries):
    """Nothing registrable at all: no report, and nothing written."""
    assert plans.register_planned(campaign.root, entries) is None
    assert campaign.records(schema.EXPERIMENT) == []


def test_a_dict_with_no_title_is_registrable_input_and_is_skipped(campaign):
    """A dict IS an entry, so it reaches the writer and is reported — the
    difference from the case above is that there was something to judge."""
    written = plans.register_planned(campaign.root, [{"not": "a dict"}])
    assert written == {"ids": [], "skipped_existing": 1}
    assert campaign.records(schema.EXPERIMENT) == []


def test_no_campaign_means_no_planned_rows(tmp_path):
    assert plans.register_planned(tmp_path, [{"title": "pH series"}]) is None


# ── the accessor the planning agent uses ──────────────────────────────────

def test_plan_experiments_reads_an_experiment_plan():
    plan = {"proposed_experiments": [
        {"experiment_name": "A", "hypothesis": "h"},
        {"experiment_name": "B"}, "junk"]}
    assert [e["experiment_name"] for e in plan_experiments(plan)] == ["A", "B"]


def test_plan_experiments_refuses_a_portfolio():
    """A direction has nothing to measure, so it is not an experiment — and
    the shim means a portfolio always carries a proposed_experiments entry."""
    portfolio = {"type": "ideation", "directions": [{"id": "D1"}],
                 "proposed_experiments": [{"experiment_name": "shim"}]}
    assert plan_experiments(portfolio) == []
    assert plan_experiments({"directions": [{"id": "D1"}]}) == []


@pytest.mark.parametrize("plan", [None, {}, "a plan", {"proposed_experiments": None}])
def test_plan_experiments_tolerates_anything(plan):
    assert plan_experiments(plan) == []


# ── the prompt the meta reads ─────────────────────────────────────────────

def _summary(n_files, n_records, *, suffix=".npy"):
    files = [f"/s/analysis/results/run/out_{i}{suffix}" for i in range(n_files)]
    result = {"files_produced": files,
              "campaign_records": [f"ID{i:06d}" for i in range(n_records)]}
    summary = {"files_produced": list(files), "status": "success"}
    campaign_backed_files(summary, result)
    return summary


def test_a_long_file_list_becomes_a_count_and_citable_ids():
    summary = _summary(226, 74)
    assert len(summary["files_produced"]) == FILES_IN_SUMMARY
    assert summary["files_produced_total"] == 226
    assert len(summary["campaign_records"]) == FILES_IN_SUMMARY
    assert "campaign_find" in summary["files_note"]


def test_the_files_kept_are_the_ones_somebody_opens():
    files = ([f"/s/out_{i}.npy" for i in range(40)]
             + ["/s/figure.png", "/s/report.md", "/s/table.csv"])
    summary = {"files_produced": list(files)}
    campaign_backed_files(summary, {"files_produced": files,
                                    "campaign_records": ["ID000001"]})
    kept = summary["files_produced"]
    # Truncation must not drop the one figure in favour of forty .npy files.
    assert {"/s/figure.png", "/s/report.md", "/s/table.csv"} <= set(kept)
    assert summary["files_produced_total"] == 43


def test_without_campaign_records_the_full_list_stays():
    files = [f"/s/out_{i}.npy" for i in range(226)]
    summary = {"files_produced": list(files)}
    campaign_backed_files(summary, {"files_produced": files})
    assert summary["files_produced"] == files
    assert "files_produced_total" not in summary and "files_note" not in summary


def test_a_short_list_is_left_alone_but_the_ids_still_travel():
    summary = _summary(3, 3)
    assert len(summary["files_produced"]) == 3
    assert summary["campaign_records"] == ["ID000000", "ID000001", "ID000002"]
    assert "files_note" not in summary


def test_the_summary_stays_json_serialisable():
    json.dumps(_summary(226, 74))


# ── the contract the meta reads it through ────────────────────────────────

def test_run_task_only_gains_the_field_when_there_is_a_campaign():
    """`campaign_records` is absent without a campaign, so a caller that
    does not know about it sees the contract it always saw."""
    import inspect

    from scilink.agents.exp_agents import analysis_orchestrator as mod
    source = inspect.getsource(mod.AnalysisOrchestratorAgent.run_task)
    assert 'if campaign_records:' in source
    assert 'result["campaign_records"] = campaign_records' in source


def test_the_ledger_keeps_every_path():
    """The pruning is for the prompt only: the ledger entry a later
    delegation and the UI read must still carry the full list."""
    import inspect

    from scilink.agents.meta_agent import meta_orchestrator as mod
    source = inspect.getsource(mod.MetaOrchestratorAgent._close_delegation)
    assert '"files_produced": result.get("files_produced", [])' in source
    assert '"campaign_records": result.get("campaign_records", [])' in source
