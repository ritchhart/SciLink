#!/usr/bin/env python3
"""scilink campaign — the samples, experiments, data and results of one campaign.

A campaign is what a session is about: a sample set, the experiments run on
it, the data those produced and the results derived from that data. It lives
beside the session as plain text (``campaign.json``) so it can be read, fixed
and diffed without the app.

    scilink campaign init <id> [--title T] [--objective O]
    scilink campaign list [--root DIR]        # campaigns under a directory
    scilink campaign show                     # where the campaign stands
    scilink campaign questions                # what is waiting on you
    scilink campaign browse <kind> [--limit N] [--offset N]
    scilink campaign get <record id>          # a record and what is attached
    scilink campaign file <record id>         # the file it names, on disk now
    scilink campaign notebook [--set FILE|-] [--append]
    scilink campaign set [--title T] [--objective O] [--status S]
                         [--id-style random|reflect]
    scilink campaign add <kind> --label L     # a batch, sample, experiment, ...
    scilink campaign link <record id> <other id> --field sample_ids
    scilink campaign ingest [--apply]         # read notebook/, propose links
    scilink campaign adopt [--apply]          # agent outputs, from run records
    scilink campaign query "SELECT ..."       # one SELECT over the index
    scilink campaign tables                   # what a query may refer to

``--root`` defaults to the working directory, and the campaign is looked for
at or ABOVE it, so this works from inside a session's ``analysis/`` as well as
from the session root. A campaign id is meant to be transcribable into a paper
notebook: ``CdSeNPs_ElectrodeFabrication_122526``.

Every read command takes ``--json`` and prints the same dict the web UI is
served (``scilink/campaign/views.py``). That is deliberate: the UI is the
primary surface, so the terminal shows a rendering of the view rather than a
second answer computed its own way, and a view that is wrong is wrong in both
places at once.
"""

import argparse
import json
import sys
from pathlib import Path

from scilink.ui import vocabulary as V

#: Rows a table prints before it says how many more there are.
SHOWN = 10


def _open(root, *, read_only=False):
    """The campaign at or above ``root`` — a child directory's is its session's."""
    from scilink.campaign import CampaignError, find_campaign, open_campaign
    start = Path(root) if root else Path.cwd()
    found = find_campaign(start)
    if found is None:
        raise CampaignError(
            f"No campaign at or above {start.resolve()}.\n"
            f"   {V.CAMPAIGN['no_campaign']}")
    return open_campaign(found, read_only=read_only)


def _emit(view, as_json: bool) -> bool:
    """Print the view as JSON when asked. True when that was the whole job."""
    if as_json:
        print(json.dumps(view, indent=2, default=str))
        return True
    return False


def _clip(text, width: int) -> str:
    text = "" if text is None else str(text)
    return text if len(text) <= width else text[:width - 1] + "…"


# ── show ──────────────────────────────────────────────────────────────────

def _show(camp, args) -> int:
    from scilink.campaign import views

    view = views.status_view(camp)
    if _emit(view, args.json):
        return 0

    print(f"{V.CAMPAIGN['emoji']}  {view['id']}  —  {view['title']}")
    if view["objective"]:
        print(f"   objective: {_clip(view['objective'], 90)}")
    print(f"   status: {view['status']}   root: {view['root']}")

    print()
    for kind in ("batch", "sample", "experiment", "datafile", "result"):
        words = V.record_kind(kind)
        count = view["counts"][kind]
        line = f"   {words['emoji']} {words['many']:<12} {count:>6}"
        progress = view["progress"].get(kind)
        if progress and count:
            line += "   " + ", ".join(
                f"{n} {V.CAMPAIGN['statuses'].get(s, s)}"
                for s, n in sorted(progress["by_status"].items()))
        print(line)

    _print_questions_summary(view["open_questions"])

    if view["recent_results"]:
        print(f"\n   Most recent {V.record_kind('result')['many'].lower()}:")
        for r in view["recent_results"]:
            print(f"      {r['id']}  {r['kind']:<8} {_clip(r['title'], 58)}")

    notebook = view["notebook"]
    words = V.CAMPAIGN["notebook"]
    print(f"\n   {words['title']}: " + (
        f"{notebook['lines']} line(s), last written {notebook['updated']}"
        if notebook["exists"] else words["empty"]))
    for key, folder in view["folders"].items():
        print(f"   {V.CAMPAIGN['folders'][key]['title']:<8} "
              f"{folder['files']:>5} file(s)   {folder['name']}/")
    return 0


def _print_questions_summary(counts) -> None:
    if not counts["total"]:
        print(f"\n   {V.CAMPAIGN['questions_empty']}")
        return
    print(f"\n   Open questions ({counts['total']}):")
    for tray in ("unplaced", "needs_review", "planned"):
        n = counts[tray]
        if n:
            words = V.tray_words(tray)
            print(f"      {n:>5}  {words['one'] if n == 1 else words['many']}")
    print("      (scilink campaign questions)")


# ── questions ─────────────────────────────────────────────────────────────

def _questions(camp, args) -> int:
    from scilink.campaign import views

    view = views.questions_view(camp, limit=args.limit)
    if _emit(view, args.json):
        return 0

    if not view["total"]:
        print(V.CAMPAIGN["questions_empty"])
        return 0

    for tray in ("unplaced", "needs_review", "planned"):
        words = V.tray_words(tray)
        block = view[tray]
        print(f"\n{words['title']} ({block['total']})")
        if not block["total"]:
            print(f"   {words['empty']}")
            continue
        for row in block["rows"]:
            kind = V.record_kind(row["kind"] or "")["one"] if row["kind"] else ""
            label = _clip(row["label"], 56)
            if row["path"] and label != row["path"]:
                label = f"{label}"
            note = f"   — {_clip(row['note'], 60)}" if row["note"] else ""
            print(f"   {row['id']}  [{kind:<9}] {label}{note}")
        if block["total"] > len(block["rows"]):
            print(f"   … {block['total'] - len(block['rows'])} more "
                  f"(--limit {block['total']})")
    return 0


# ── browse ────────────────────────────────────────────────────────────────

def _browse(camp, args) -> int:
    from scilink.campaign import views

    view = views.browse_view(camp, args.kind, limit=args.limit, offset=args.offset)
    if _emit(view, args.json):
        return 0

    words = V.record_kind(args.kind)
    print(f"{words['emoji']} {words['many']} — {view['total']} in "
          f"{view['table']}   ({words['blurb']})")
    if not view["rows"]:
        print("   (none)")
        return 0
    # The columns worth a line each, in the order a person reads them; a row's
    # remaining fields are in `get`, which is what an id is for.
    for row in view["rows"]:
        name = (row.get("label") or row.get("title")
                or Path(str(row.get("path") or "")).name or "-")
        bits = [f"   {row.get('id')}  {_clip(name, 46):<46}"]
        if row.get("status"):
            bits.append(f"{V.CAMPAIGN['statuses'].get(row['status'], row['status']):<9}")
        if row.get("kind"):
            bits.append(f"{row['kind']:<12}")
        for field in ("batch_id", "experiment_id"):
            if row.get(field):
                bits.append(f"{field.split('_')[0]}:{row[field]}")
        if row.get("sample_ids"):
            bits.append(f"{len(row['sample_ids'])} sample(s)")
        if row.get("needs_review"):
            bits.append("⚠ needs review")
        print(" ".join(bits))
    shown = view["offset"] + len(view["rows"])
    if shown < view["total"]:
        print(f"   … {view['total'] - shown} more (--offset {shown})")
    return 0


# ── get ───────────────────────────────────────────────────────────────────

def _file(camp, args) -> int:
    """The file a record names — where it is and whether it is still there.

    The same view the web panel's preview pane reads
    (``views.file_view``), so what the two say about a file cannot differ.
    Here it prints facts and the path; there it renders the file.
    """
    from scilink.campaign import views

    view = views.file_view(camp, args.record_id, base=camp.root)
    if view is None:
        print(f"❌ No record '{args.record_id}' in {camp.path}.", file=sys.stderr)
        return 1
    if _emit(view, args.json):
        return 0
    words = V.record_kind(view["kind"])
    print(f"{words['emoji']} {words['one']} {view['id']}  —  {_clip(view['title'], 60)}")
    if not view["path"]:
        print(f"   {V.CAMPAIGN['record']['no_path']}")
        return 0
    print(f"   {view['path']}")
    if not view["exists"]:
        print(f"   ❌ {V.CAMPAIGN['record']['missing']}")
        return 1
    size = view["size"]
    human = (f"{size} B" if size < 1024 else f"{size / 1024:.1f} KB"
             if size < 1024 * 1024 else f"{size / 1024 / 1024:.1f} MB")
    print(f"   {human}" + (f" · .{view['ext']}" if view["ext"] else ""))
    return 0


def _get(camp, args) -> int:
    from scilink.campaign import views

    view = views.record_view(camp, args.record_id)
    if view is None:
        print(f"❌ No record '{args.record_id}' in {camp.path}.", file=sys.stderr)
        return 1
    if _emit(view, args.json):
        return 0

    words = V.record_kind(view["kind"])
    record = view["record"]
    print(f"{words['emoji']} {words['one']} {record.get('id')}")
    for key, value in record.items():
        if key.startswith("_") or value in (None, "", [], {}):
            continue
        print(f"   {key:<16} {_clip(value if not isinstance(value, list) else ', '.join(map(str, value)), 90)}")
    for name, related in (view["related"] or {}).items():
        if not related:
            continue
        rows = related if isinstance(related, list) else [related]
        print(f"\n   {name} ({len(rows)})")
        for row in rows[:SHOWN]:
            label = (row.get("label") or row.get("title")
                     or Path(str(row.get("path") or "")).name or "-")
            print(f"      {row.get('id')}  {_clip(label, 66)}")
        if len(rows) > SHOWN:
            print(f"      … {len(rows) - SHOWN} more (--json for all)")
    return 0


# ── notebook ──────────────────────────────────────────────────────────────

def _notebook(camp, args) -> int:
    """Read the narrative, or replace / extend it from a file or stdin."""
    from scilink.campaign import views

    words = V.CAMPAIGN["notebook"]
    if args.set is not None:
        text = (sys.stdin.read() if args.set == "-"
                else Path(args.set).expanduser().read_text(encoding="utf-8"))
        written = camp.write_notebook(text, append=args.append)
        print(f"✅ {words['saved']}: {written['bytes']} bytes at {written['path']}")
        return 0

    view = views.notebook_view(camp)
    if _emit(view, args.json):
        return 0
    if not view["exists"]:
        print(f"{words['title']}: {words['empty']}")
        print("   Write one with:  scilink campaign notebook --set notes.md")
    else:
        if view["truncated"]:
            print(f"⚠️  {words['truncated']}\n")
        print(view["text"], end="" if view["text"].endswith("\n") else "\n")
    if view["ingested"]:
        print(f"\n   {len(view['ingested'])} notebook file(s) ingested as data:")
        for row in view["ingested"][:SHOWN]:
            print(f"      {row['id']}  {Path(str(row['path'])).name}")
    return 0


# ── ingest / adopt ────────────────────────────────────────────────────────

def _ingest(camp, args) -> int:
    from scilink.campaign import ingest, schema

    plan = ingest.scan(camp, args.source, ask_threshold=args.ask_threshold)
    summary = plan.summary()
    print(f"{summary['files']} file(s) under {plan.source}")
    print(f"  data {summary['data']}" + "".join(
        f"   {c} {n}" for c, n in (summary.get("other") or {}).items()))
    for evidence, count in sorted((summary.get("by_evidence") or {}).items()):
        shown = {"content": "linked from the file's contents",
                 "name": "proposed from the filename (needs review)",
                 "none": "no sample found"}.get(evidence, evidence)
        print(f"  {count:>4}  {shown}")

    if args.verbose:
        for p in plan.proposals:
            where = (f"{p.batch_label} / {len(p.sample_labels)} sample(s)"
                     if p.batch_label else "-")
            print(f"    [{p.evidence:7}] {p.path.name:48} {where}")

    for request in plan.schema_requests:
        print(f"\n⚠️  {request.question}")

    if plan.blocked:
        print(f"\n🛑 {plan.block_question}")
        print("\nNothing was written. Answer that, or re-run with a lower "
              "--ask-threshold to ingest anyway.")
        return 2

    if not args.apply:
        print("\n(dry run — pass --apply to write these records)")
        return 0

    written = ingest.apply(camp, plan, include_unresolved=not args.skip_unresolved)
    parts = [f"{schema.TABLE[k]} {written[k]}" for k in schema.KINDS if written.get(k)]
    print("\n✅ wrote " + ("   ".join(parts) if parts else "nothing")
          + (f"   (skipped {written['skipped']} already registered)"
             if written.get("skipped") else ""))
    _print_questions_summary(_question_counts(camp))
    return 0


def _adopt(camp, args) -> int:
    """Register what the agents left, from their own run records."""
    from scilink.campaign import runs

    sources = _checkpoints(args.session or camp.root)
    if not sources:
        print(f"No checkpoint.json with run records under "
              f"{Path(args.session or camp.root).resolve()}.")
        print("A run record is what links an agent's output to a sample; "
              "without one the files under results/ can only be guessed at.")
        return 1

    records = []
    for path in sources:
        found = runs.from_checkpoint(path)
        print(f"{len(found):>4} run record(s)  {path}")
        records.extend(found)

    if not args.apply:
        succeeded = sum(1 for r in records
                        if str(r.get("status") or "").lower() == "success")
        print(f"\n{len(records)} run(s), {succeeded} successful. "
              "(dry run — pass --apply to write their products as results)")
        return 0

    report = runs.adopt(camp, records, include_failed=args.include_failed,
                        max_inherited_samples=args.max_samples)
    print(f"\n✅ {report['adopted']} run(s) adopted, "
          f"{report['results']} result(s) written"
          + (f", {report['skipped_existing']} already registered"
             if report["skipped_existing"] else "")
          + (f", {report['skipped_failed']} failed run(s) skipped"
             if report["skipped_failed"] else ""))
    if report["no_products"]:
        print(f"   {len(report['no_products'])} run(s) succeeded but declared "
              "no products: nothing to record.")
    for source in report["unresolved_inputs"]:
        print(f"   ⚠️  input not in the campaign: {source}")
    _print_questions_summary(_question_counts(camp))
    return 0


def _question_counts(camp) -> dict:
    questions = camp.open_questions()
    counts = {k: len(v) for k, v in questions.items()}
    counts["total"] = sum(counts.values())
    return counts


def _checkpoints(start) -> list:
    """Every ``checkpoint.json`` at or under ``start``, shallowest first.

    A meta session keeps one per child (``analysis/``, ``planning/``), so the
    session root is the useful thing to point at.
    """
    base = Path(start).expanduser().resolve()
    if base.is_file():
        return [base]
    found = sorted((p for p in base.rglob("checkpoint.json") if p.is_file()),
                   key=lambda p: (len(p.parts), str(p)))
    return found


def main():
    from scilink.campaign import (CampaignError, SchemaError, discover, ids,
                                  index, init, schema, views)
    from scilink.campaign.ingest import IngestBlocked

    parser = argparse.ArgumentParser(prog="scilink campaign", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", help="campaign directory (default: working directory)")
    parser.add_argument("--json", action="store_true",
                        help="print the view the web UI is served, verbatim")
    sub = parser.add_subparsers(dest="action", required=True)

    p_init = sub.add_parser("init", help="create a campaign here")
    p_init.add_argument("campaign_id", help="transcribable id, e.g. CdSe_Electrodes_122526")
    p_init.add_argument("--title", default="")
    p_init.add_argument("--objective", default="")

    p_list = sub.add_parser("list", help="campaigns at or under --root")
    p_list.add_argument("--depth", type=int, default=2)

    sub.add_parser("show", help="where the campaign stands")
    sub.add_parser("tables", help="tables and columns a query may use")

    p_q = sub.add_parser("questions", help="what is waiting on you")
    p_q.add_argument("--limit", type=int, default=views.PAGE)

    p_browse = sub.add_parser("browse", help="one kind's records")
    p_browse.add_argument("kind", choices=list(schema.KINDS))
    p_browse.add_argument("--limit", type=int, default=views.PAGE)
    p_browse.add_argument("--offset", type=int, default=0)

    p_nb = sub.add_parser("notebook", help="the narrative you write")
    p_nb.add_argument("--set", metavar="FILE",
                      help="replace it from a file, or '-' for stdin")
    p_nb.add_argument("--append", action="store_true",
                      help="with --set: add to what is there instead")

    p_set = sub.add_parser("set", help="the campaign's own title, objective, status")
    p_set.add_argument("--title")
    p_set.add_argument("--objective")
    p_set.add_argument("--status")
    p_set.add_argument("--id-style", dest="id_style", choices=ids.STYLES,
                       help="how NEW record ids are minted; records already "
                            "minted keep theirs")

    p_add = sub.add_parser("add", help="add a record")
    p_add.add_argument("kind", choices=list(schema.KINDS))
    p_add.add_argument("--label", help="batch/sample label, or experiment/result title")
    p_add.add_argument("--path", help="datafile/result path")
    p_add.add_argument("--batch", help="batch id (sample only)")
    p_add.add_argument("--status", help=f"one of {schema.BATCH_STATUS} etc.")
    p_add.add_argument("--count", type=int, help="planned_count (batch only)")
    p_add.add_argument("--fields", help="extra fields as a JSON object")

    p_get = sub.add_parser("get", help="one record and what is attached to it")
    p_get.add_argument("record_id")

    p_file = sub.add_parser("file", help="the file a record names")
    p_file.add_argument("record_id")

    p_link = sub.add_parser("link", help="append an id to a list-valued field")
    p_link.add_argument("record_id")
    p_link.add_argument("other_id")
    p_link.add_argument("--field", default="sample_ids",
                        choices=sorted(schema.MULTI))

    p_query = sub.add_parser("query", help="one SELECT over the index")
    p_query.add_argument("sql")
    p_query.add_argument("--limit", type=int, default=50)

    p_ing = sub.add_parser("ingest", help="read notebook/ and propose where files belong")
    p_ing.add_argument("--source", help="directory to read (default: <campaign>/notebook)")
    p_ing.add_argument("--apply", action="store_true",
                       help="write the records (default is a dry run)")
    p_ing.add_argument("--skip-unresolved", action="store_true",
                       help="do not register files with no sample found")
    p_ing.add_argument("--ask-threshold", type=float, default=0.5,
                       help="unresolved share that stops the run and asks once")
    p_ing.add_argument("-v", "--verbose", action="store_true",
                       help="one line per file")

    p_adopt = sub.add_parser(
        "adopt", help="register agent outputs from their own run records")
    p_adopt.add_argument("--session", help="session root or checkpoint.json "
                                           "(default: the campaign root)")
    p_adopt.add_argument("--apply", action="store_true",
                         help="write the records (default is a dry run)")
    p_adopt.add_argument("--include-failed", action="store_true",
                         help="adopt runs that failed or their verifier rejected")
    p_adopt.add_argument("--max-samples", type=int, default=96,
                         help="samples behind one result before the link is "
                              "left to derived_from")

    args = parser.parse_args()
    root = args.root

    try:
        if args.action == "init":
            camp = init(root or Path.cwd(), args.campaign_id,
                        title=args.title, objective=args.objective)
            print(f"✅ Campaign '{args.campaign_id}' created at {camp.root}")
            print(f"   {camp.path.name}, notebook/, outputs/")
            return 0

        if args.action == "list":
            found = discover(root or Path.cwd(), max_depth=args.depth)
            if not found:
                print(f"No campaign under {Path(root or Path.cwd()).resolve()}.")
                return 0
            if _emit(found, args.json):
                return 0
            for c in found:
                counts = "  ".join(f"{k}:{v}" for k, v in c["counts"].items() if v)
                print(f"{c['id'] or '(no id)':40} {c['status'] or '':8} {counts}")
                print(f"    {c['root']}")
            return 0

        camp = _open(root)

        if args.action == "show":
            return _show(camp, args)

        if args.action == "questions":
            return _questions(camp, args)

        if args.action == "browse":
            return _browse(camp, args)

        if args.action == "notebook":
            return _notebook(camp, args)

        if args.action == "tables":
            view = views.tables_view(camp)
            if _emit(view, args.json):
                return 0
            if not view["available"]:
                print(f"❌ {V.CAMPAIGN['query']['unavailable']}  ({view['error']})")
                return 1
            for name, cols in view["tables"].items():
                print(f"{name}\n    {', '.join(cols)}")
            return 0

        if args.action == "set":
            changes = {k: v for k, v in (("title", args.title),
                                         ("objective", args.objective),
                                         ("status", args.status),
                                         ("id_style", args.id_style)) if v is not None}
            if not changes:
                print("Nothing to set. Pass --title, --objective, --status "
                      "or --id-style.")
                return 1
            doc = camp.set_meta(**changes)
            print(f"✅ {doc.get('id')}  —  {doc.get('title')}")
            return 0

        if args.action == "add":
            record = json.loads(args.fields) if args.fields else {}
            if args.label:
                record["title" if args.kind in ("experiment", "result") else "label"] = args.label
            for key, value in (("path", args.path), ("batch_id", args.batch),
                               ("status", args.status), ("planned_count", args.count)):
                if value is not None:
                    record[key] = value
            record.setdefault("source", "manual")
            new_id = camp.add(args.kind, record)
            print(f"✅ {V.record_kind(args.kind)['one']} {new_id}")
            return 0

        if args.action == "get":
            return _get(camp, args)

        if args.action == "file":
            return _file(camp, args)

        if args.action == "link":
            record = camp.link(args.record_id, args.other_id, args.field)
            print(f"✅ {record['id']}.{args.field} = "
                  f"{', '.join(record.get(args.field) or [])}")
            return 0

        if args.action == "query":
            rows = index.query(camp, args.sql, limit=args.limit)
            if not rows:
                print(V.CAMPAIGN["query"]["no_rows"])
                return 0
            print(json.dumps(rows, indent=2, default=str))
            return 0

        if args.action == "ingest":
            return _ingest(camp, args)

        if args.action == "adopt":
            return _adopt(camp, args)

    except SchemaError as exc:
        print(f"❌ Refused: {exc}", file=sys.stderr)
        return 1
    except IngestBlocked as exc:
        print(f"🛑 {exc}", file=sys.stderr)
        return 2
    except (CampaignError, index.QueryRefused, json.JSONDecodeError, OSError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
