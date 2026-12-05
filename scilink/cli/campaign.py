#!/usr/bin/env python3
"""scilink campaign — the samples, experiments, data and results of one campaign.

A campaign is what a session is about: a sample set, the experiments run on
it, the data those produced and the results derived from that data. It lives
beside the session as plain text (``campaign.json``) so it can be read, fixed
and diffed without the app.

    scilink campaign init <id> [--title T] [--objective O]
    scilink campaign list [--root DIR]        # campaigns under a directory
    scilink campaign show [--root DIR]        # counts, open questions
    scilink campaign add <kind> --label L     # a batch, sample, experiment, ...
    scilink campaign get <record id>
    scilink campaign link <record id> <other id> --field sample_ids
    scilink campaign query "SELECT ..."       # one SELECT over the index
    scilink campaign tables                   # what a query may refer to

``--root`` defaults to the working directory. A campaign id is meant to be
transcribable into a paper notebook: ``CdSeNPs_ElectrodeFabrication_122526``.
"""

import argparse
import json
import sys
from pathlib import Path


def _open(root, *, read_only=False):
    from scilink.campaign import open_campaign
    return open_campaign(root or Path.cwd(), read_only=read_only)


def _print_counts(camp) -> None:
    from scilink.campaign import schema
    doc = camp.document()
    print(f"{doc.get('id')}  —  {doc.get('title') or 'untitled'}")
    if doc.get("objective"):
        print(f"  objective: {doc['objective']}")
    print(f"  status: {doc.get('status') or 'active'}   root: {camp.root}")
    counts = camp.counts()
    print("  " + "   ".join(f"{schema.TABLE[k]} {counts[k]}" for k in schema.KINDS))


def _print_open_questions(camp) -> None:
    q = camp.open_questions()
    total = sum(len(v) for v in q.values())
    if not total:
        print("\nNothing is waiting on you.")
        return
    print(f"\nOpen questions ({total}):")
    if q["unplaced"]:
        print(f"  {len(q['unplaced'])} data file(s) with no sample or experiment")
        for r in q["unplaced"][:5]:
            print(f"      {r.get('id')}  {Path(str(r.get('path'))).name}")
    if q["needs_review"]:
        print(f"  {len(q['needs_review'])} record(s) an agent was unsure about")
        for r in q["needs_review"][:5]:
            print(f"      {r.get('id')}  [{r.get('_kind')}] "
                  f"{r.get('label') or r.get('title') or r.get('path')}"
                  f"{'  — ' + r['review_note'] if r.get('review_note') else ''}")
    if q["planned"]:
        print(f"  {len(q['planned'])} planned batch(es)/experiment(s) with nothing run")
        for r in q["planned"][:5]:
            print(f"      {r.get('id')}  [{r.get('_kind')}] "
                  f"{r.get('label') or r.get('title')}")


def main():
    from scilink.campaign import (CampaignError, SchemaError, discover, index,
                                  init, schema)

    parser = argparse.ArgumentParser(prog="scilink campaign", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", help="campaign directory (default: working directory)")
    sub = parser.add_subparsers(dest="action", required=True)

    p_init = sub.add_parser("init", help="create a campaign here")
    p_init.add_argument("campaign_id", help="transcribable id, e.g. CdSe_Electrodes_122526")
    p_init.add_argument("--title", default="")
    p_init.add_argument("--objective", default="")

    p_list = sub.add_parser("list", help="campaigns at or under --root")
    p_list.add_argument("--depth", type=int, default=2)

    sub.add_parser("show", help="counts and what is waiting on you")
    sub.add_parser("tables", help="tables and columns a query may use")

    p_add = sub.add_parser("add", help="add a record")
    p_add.add_argument("kind", choices=list(schema.KINDS))
    p_add.add_argument("--label", help="batch/sample label, or experiment/result title")
    p_add.add_argument("--path", help="datafile/result path")
    p_add.add_argument("--batch", help="batch id (sample only)")
    p_add.add_argument("--status", help=f"one of {schema.BATCH_STATUS} etc.")
    p_add.add_argument("--count", type=int, help="planned_count (batch only)")
    p_add.add_argument("--json", help="extra fields as a JSON object")

    p_get = sub.add_parser("get", help="one record by id")
    p_get.add_argument("record_id")

    p_link = sub.add_parser("link", help="append an id to a list-valued field")
    p_link.add_argument("record_id")
    p_link.add_argument("other_id")
    p_link.add_argument("--field", default="sample_ids",
                        choices=sorted(schema.MULTI))

    p_query = sub.add_parser("query", help="one SELECT over the index")
    p_query.add_argument("sql")
    p_query.add_argument("--limit", type=int, default=50)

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
            for c in found:
                counts = "  ".join(f"{k}:{v}" for k, v in c["counts"].items() if v)
                print(f"{c['id'] or '(no id)':40} {c['status'] or '':8} {counts}")
                print(f"    {c['root']}")
            return 0

        camp = _open(root)

        if args.action == "show":
            _print_counts(camp)
            _print_open_questions(camp)
            return 0

        if args.action == "tables":
            for name, cols in index.tables(camp).items():
                print(f"{name}\n    {', '.join(cols)}")
            return 0

        if args.action == "add":
            record = json.loads(args.json) if args.json else {}
            if args.label:
                record["title" if args.kind in ("experiment", "result") else "label"] = args.label
            for key, value in (("path", args.path), ("batch_id", args.batch),
                               ("status", args.status), ("planned_count", args.count)):
                if value is not None:
                    record[key] = value
            record.setdefault("source", "manual")
            new_id = camp.add(args.kind, record)
            print(f"✅ {args.kind} {new_id}")
            return 0

        if args.action == "get":
            record = camp.get(args.record_id)
            if record is None:
                print(f"❌ No record '{args.record_id}' in {camp.path}.")
                return 1
            print(json.dumps(record, indent=2, default=str))
            return 0

        if args.action == "link":
            record = camp.link(args.record_id, args.other_id, args.field)
            print(f"✅ {record['id']}.{args.field} = "
                  f"{', '.join(record.get(args.field) or [])}")
            return 0

        if args.action == "query":
            rows = index.query(camp, args.sql, limit=args.limit)
            if not rows:
                print("(no rows)")
                return 0
            print(json.dumps(rows, indent=2, default=str))
            return 0

    except SchemaError as exc:
        print(f"❌ Refused: {exc}", file=sys.stderr)
        return 1
    except (CampaignError, index.QueryRefused, json.JSONDecodeError, OSError) as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
