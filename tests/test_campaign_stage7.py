"""Six changes a person asked for after driving the panel (2026-12-05).

Three are words and columns, three are load-bearing:

**Typed, optionally label-bearing ids.** A batch id starts with ``B`` and a
sample id with ``S``, and ``id_style: reflect`` spends up to four characters
on the record's own label. Both are checked here against the property that
matters — an id stays a valid record id, and uniqueness is still CHECKED
rather than argued, including when a label space is crowded.

**Columns a kind actually has.** ``kind`` is declared on a datafile and a
result only, so a browser showing it for every kind left an empty column
that reads as missing data. ``display_columns`` decides per kind, in the
view, because which fields exist is a schema fact.

**The file a record names.** ``file_view`` reports it as facts (there or
not, how big, fetchable or not) and the surfaces render; a path outside the
area a surface is fenced on is reported, never served.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scilink.campaign import ids, schema, store, views                # noqa: E402
from scilink.server.app import create_app                             # noqa: E402
from scilink.server.session_manager import WebSession                 # noqa: E402


@pytest.fixture
def web(tmp_path):
    """A client over a session whose campaign holds a real file."""
    root = tmp_path / "sessions"
    root.mkdir()
    app = create_app(root, serve_frontend=False)
    sdir = root / "analysis_campaign_20261205_120000"
    sdir.mkdir()
    campaign = store.init(sdir, "Stage7_Campaign_120526", title="Stage 7")
    batch = campaign.add(schema.BATCH, {"label": "Plate 1"})
    sample = campaign.add(schema.SAMPLE, {"label": "A1", "batch_id": batch})
    table = sdir / "outputs" / "onsets.csv"
    table.write_text("sample,od450\nA1,0.21\nA2,0.44\n", encoding="utf-8")
    result = campaign.add(schema.RESULT, {
        "title": "Onset table", "kind": "table", "path": str(table),
        "sample_ids": [sample]})
    # A result whose file is registered somewhere else entirely — the shape an
    # adopted campaign has, and the one that must never be served.
    elsewhere = tmp_path / "not_the_session" / "secret.csv"
    elsewhere.parent.mkdir()
    elsewhere.write_text("a,b\n", encoding="utf-8")
    outside = campaign.add(schema.RESULT, {"title": "Elsewhere", "kind": "table",
                                           "path": str(elsewhere)})
    gone = campaign.add(schema.RESULT, {"title": "Moved away", "kind": "table",
                                        "path": str(sdir / "outputs" / "gone.csv")})
    bare = campaign.add(schema.RESULT, {"title": "A number", "kind": "other"})
    mgr = app.state.manager_for_user("default")
    mgr._sessions[sdir.name] = WebSession(
        id=sdir.name, session_dir=str(sdir), mode="analyze", model="m",
        autonomy="autonomous", agent=SimpleNamespace())
    return SimpleNamespace(
        client=TestClient(app), app=app, id=sdir.name, dir=sdir,
        campaign=campaign,
        ids={"batch": batch, "sample": sample, "result": result,
             "outside": outside, "gone": gone, "bare": bare},
        url=f"/api/v1/sessions/{sdir.name}/campaign")


# ── typed ids ─────────────────────────────────────────────────────────────

def test_a_batch_id_starts_with_b_and_a_sample_id_with_s(tmp_path):
    campaign = store.init(tmp_path, "Typed_Ids_120526")
    batch = campaign.add(schema.BATCH, {"label": "Plate 1"})
    sample = campaign.add(schema.SAMPLE, {"label": "A1", "batch_id": batch})
    assert batch.startswith("B") and sample.startswith("S")
    # A prefixed id is an ORDINARY record id: nothing validates differently,
    # which is what keeps every id minted before this valid.
    assert ids.is_record_id(batch) and ids.is_record_id(sample)
    assert len(batch) == len(sample) == ids.ID_LENGTH


def test_the_other_three_kinds_are_not_prefixed(tmp_path):
    """Only what a person writes on a vial earns a letter."""
    campaign = store.init(tmp_path, "Typed_Ids_120526")
    assert set(ids.PREFIX) == {"batch", "sample"}
    for kind, record in ((schema.EXPERIMENT, {"title": "Screen"}),
                         (schema.DATAFILE, {"path": "/tmp/x.csv"}),
                         (schema.RESULT, {"title": "Fit"})):
        assert ids.is_record_id(campaign.add(kind, record))


def test_every_prefix_letter_is_in_the_alphabet():
    """A prefix outside it would mint ids that fail their own validator."""
    for letter in ids.PREFIX.values():
        assert letter in ids.ALPHABET


def test_reflect_puts_the_label_in_the_id(tmp_path):
    campaign = store.init(tmp_path, "Reflect_Ids_120526")
    campaign.set_meta(id_style="reflect")
    batch = campaign.add(schema.BATCH, {"label": "Plate 12"})
    minted = campaign.add_many(schema.SAMPLE, [
        {"label": "A1", "batch_id": batch}, {"label": "B10", "batch_id": batch}])
    assert batch.startswith("BP1AT")           # B + PLAT(e) folded
    assert minted[0].startswith("SA1")
    assert minted[1].startswith("SB10")
    assert all(ids.is_record_id(i) for i in [batch, *minted])


def test_random_is_the_default_and_an_old_document_reads_as_random(tmp_path):
    campaign = store.init(tmp_path, "Default_Ids_120526")
    assert campaign.document()["id_style"] == ids.STYLE_RANDOM
    # A document written before the field existed.
    doc = campaign.document()
    doc.pop("id_style")
    campaign.path.write_text(json.dumps(doc), encoding="utf-8")
    assert views.status_view(campaign)["id_style"] == ids.STYLE_RANDOM
    assert campaign.add(schema.SAMPLE, {"label": "A1"}).startswith("S")


def test_a_label_with_nothing_usable_still_mints(tmp_path):
    """An emoji label folds to nothing; that record gets a random tail."""
    campaign = store.init(tmp_path, "Odd_Labels_120526")
    campaign.set_meta(id_style="reflect")
    for label in ("—", "🧫", "", "   "):
        rid = campaign.add(schema.SAMPLE, {"label": label or "x"})
        assert ids.is_record_id(rid) and rid.startswith("S")


def test_the_ambiguous_letters_never_reach_an_id(tmp_path):
    """I, L, O and U are what ruin a hand-copied id — a label full of them
    must be folded, not passed through."""
    campaign = store.init(tmp_path, "Folding_120526")
    campaign.set_meta(id_style="reflect")
    rid = campaign.add(schema.SAMPLE, {"label": "OIL-UP"})
    assert ids.is_record_id(rid)
    assert set(rid) <= set(ids.ALPHABET)
    assert ids.fold_label("OIL") == "01" + "1"      # O->0, I->1, L->1


def test_a_crowded_label_space_shortens_the_stem_instead_of_spinning():
    """`reflect` leaves three random characters per stem. Minting must walk
    to a shorter stem rather than redraw forever, and must never hand out an
    id that is taken."""
    taken = set()
    for _ in range(400):
        rid = ids.mint(taken, kind="sample", label="A1", style="reflect")
        assert rid not in taken
        taken.add(rid)
    assert all(ids.is_record_id(r) for r in taken)
    assert all(r.startswith("S") for r in taken)


def test_mint_with_no_arguments_is_the_original_draw():
    """Every caller that does not care about kind or label is untouched."""
    plain = ids.mint()
    assert ids.is_record_id(plain) and len(plain) == ids.ID_LENGTH


def test_an_unknown_id_style_is_refused_with_both_names(tmp_path):
    campaign = store.init(tmp_path, "Bad_Style_120526")
    with pytest.raises(store.CampaignError) as exc:
        campaign.set_meta(id_style="sequential")
    assert "random" in str(exc.value) and "reflect" in str(exc.value)


def test_the_style_is_settable_over_http_and_shown_in_the_snapshot(web):
    body = web.client.patch(web.url, json={"id_style": "reflect"}).json()
    assert body["id_style"] == "reflect"
    assert web.client.get(web.url).json()["id_style"] == "reflect"
    assert web.client.patch(web.url, json={"id_style": "nope"}).status_code == 400


# ── columns a kind actually has ───────────────────────────────────────────

@pytest.mark.parametrize("kind,classifier", [
    (schema.BATCH, "status"), (schema.SAMPLE, "status"),
    (schema.EXPERIMENT, "status"), (schema.DATAFILE, "kind"),
    (schema.RESULT, "kind"),
])
def test_a_kind_shows_the_column_it_has(kind, classifier):
    """`kind` is declared on a datafile and a result only; `status` on the
    three with a lifecycle. Showing the other one leaves an empty column,
    which reads as missing data rather than as an absent field."""
    columns = views.display_columns(kind)
    assert columns == ["id", "name", "created", classifier, "links"]
    declared = schema.known_fields(kind)
    assert classifier in declared
    assert ("kind" in declared) == (classifier == "kind")


def test_created_is_a_column_on_every_kind(web):
    for kind in schema.KINDS:
        body = web.client.get(f"{web.url}/records/{kind}").json()
        assert "created" in body["display_columns"]
        for row in body["rows"]:
            assert row.get("created"), f"{kind} row has no created stamp"


def test_browse_carries_the_display_columns_to_the_surface(web):
    body = web.client.get(f"{web.url}/records/sample").json()
    assert body == views.browse_view(web.campaign, "sample")
    assert body["display_columns"] == views.display_columns("sample")
    # The full field list stays, for a caller that wants every column.
    assert set(body["display_columns"]) - {"name", "links"} <= set(body["columns"])


# ── the file a record names ───────────────────────────────────────────────

def test_a_file_on_disk_is_reported_with_a_fetchable_path(web):
    view = web.client.get(f"{web.url}/record/{web.ids['result']}/file").json()
    assert view == views.file_view(web.campaign, web.ids["result"],
                                   base=web.dir)
    assert view["exists"] and view["served"]
    assert view["rel"] == "outputs/onsets.csv" and view["ext"] == "csv"
    assert view["size"] == 29 and view["reason"] is None
    # `rel` is what the session's own file route takes, which is the point of
    # returning it rather than a second way to serve bytes.
    served = web.client.get(
        f"/api/v1/sessions/{web.id}/files?path={view['rel']}")
    assert served.status_code == 200 and "od450" in served.text


def test_a_file_registered_outside_the_session_is_not_served(web):
    """An adopted campaign cites another session's files, and a hand-edited
    document can name anything at all. Reported, never fetched."""
    view = web.client.get(f"{web.url}/record/{web.ids['outside']}/file").json()
    assert view["exists"] is True          # it IS there
    assert view["served"] is False and view["reason"] == "outside"
    assert view["rel"] is None
    # And the route it would have been fetched through refuses it anyway.
    assert web.client.get(
        f"/api/v1/sessions/{web.id}/files?path=../not_the_session/secret.csv"
    ).status_code == 403


def test_a_moved_file_says_so_rather_than_pretending(web):
    view = web.client.get(f"{web.url}/record/{web.ids['gone']}/file").json()
    assert view["exists"] is False and view["reason"] == "missing"
    assert view["served"] is False


def test_a_record_with_no_file_is_not_an_error(web):
    """A result can be a number. The pane says so and shows nothing."""
    view = web.client.get(f"{web.url}/record/{web.ids['bare']}/file").json()
    assert view["reason"] == "no_path" and view["path"] == ""
    assert view["served"] is False


def test_a_relative_path_resolves_against_the_campaign_not_the_cwd(tmp_path, monkeypatch):
    """`outputs/x.csv` written from the campaign root must resolve the same
    way for a server started somewhere else."""
    campaign = store.init(tmp_path / "camp", "Relative_120526")
    (campaign.root / "outputs" / "x.csv").write_text("a,b\n", encoding="utf-8")
    rid = campaign.add(schema.RESULT, {"title": "Rel", "path": "outputs/x.csv"})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    view = views.file_view(campaign, rid, base=campaign.root)
    assert view["exists"] and view["served"] and view["rel"] == "outputs/x.csv"


def test_the_file_view_has_no_rendering_decision_in_it(web):
    """Facts only. A second classifier here would drift from the frontend's
    extension dispatcher, which is the duplication views.py exists to stop."""
    view = views.file_view(web.campaign, web.ids["result"], base=web.dir)
    assert "media" not in view and "preview" not in view
    assert view["ext"] == "csv"


def test_an_unknown_record_is_404_from_the_file_endpoint(web):
    assert web.client.get(f"{web.url}/record/ZZZZZZZZ/file").status_code == 404


# ── the words ─────────────────────────────────────────────────────────────

def test_every_view_the_panel_renders_has_a_word():
    from scilink.ui import vocabulary as V

    views_words = V.CAMPAIGN["views"]
    assert set(views_words) == {"status", "trays", "browse", "notebook", "query"}
    assert views_words["status"] == "Summary"
    # The notebook and query views had their words already; one source now.
    assert views_words["notebook"] == V.CAMPAIGN["notebook"]["title"]
    assert views_words["query"] == V.CAMPAIGN["query"]["title"]
    for key in ("back", "preview", "no_path", "missing", "outside"):
        assert V.CAMPAIGN["record"][key], key
    assert set(V.CAMPAIGN["ids"]["styles"]) == set(ids.STYLES)


def test_the_panel_holds_no_view_label_of_its_own():
    """These were spelled in the .tsx, which is how "Status" survived a
    rename in the vocabulary. The words come from VOCAB now."""
    panel = (Path(__file__).resolve().parents[1] / "webui" / "src" /
             "components" / "CampaignPanel.tsx").read_text(encoding="utf-8")
    for literal in ('"Status"', '"Records"', '"Waiting'):
        assert literal not in panel, f"{literal} is back in the panel"
    assert "C.views[v]" in panel


def test_the_frontend_bundle_carries_the_new_words():
    from scilink.ui import vocabulary as V

    ts = (Path(__file__).resolve().parents[1] / "webui" / "src" /
          "vocabulary.ts").read_text(encoding="utf-8")
    start = ts.index("export const VOCAB = ") + len("export const VOCAB = ")
    vocab = json.loads(ts[start:ts.rindex(" as const;")])
    assert vocab["campaign"] == V.as_json()["campaign"]
    assert vocab["campaign"]["views"]["status"] == "Summary"


def test_the_preview_dispatcher_is_shared_with_the_files_tab():
    """The campaign pane renders a result's file with the Files tab's own
    dispatcher. Two preview stacks would drift apart on the first format
    added to one of them."""
    webui = Path(__file__).resolve().parents[1] / "webui" / "src" / "components"
    preview = (webui / "FilePreview.tsx").read_text(encoding="utf-8")
    panel = (webui / "CampaignPanel.tsx").read_text(encoding="utf-8")
    assert "export function PreviewBody" in preview
    assert 'from "./FilePreview"' in panel and "<PreviewBody" in panel
    # svg was missing from the Files tab's image list too, and a result that
    # is an .svg figure is exactly what this pane is for.
    assert '"svg"' in preview
