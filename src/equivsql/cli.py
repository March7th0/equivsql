"""CLI entry point for EquivSQL."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from equivsql.db import ensure_tpch_db
from equivsql.oracle import verify_sql_rewrite
from equivsql.report import write_html_report
from equivsql.tasks import ALL_TASKS, TASKS_BY_ID


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="equivsql")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list-tasks")

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("task_id", choices=sorted(TASKS_BY_ID.keys()))
    p_ver.add_argument("--mode", choices=("naive", "golden"), default="naive")
    p_ver.add_argument("--db", type=Path, default=Path("tpch_sf005.duckdb"))

    p_rep = sub.add_parser("report")
    p_rep.add_argument("results", type=Path)
    p_rep.add_argument("-o", "--output", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.cmd == "list-tasks":
        for t in ALL_TASKS:
            print(f"{t.category:14s}  {t.task_id:32s}  {t.title_en}")
        return 0
    if args.cmd == "verify":
        task = TASKS_BY_ID[args.task_id]
        db = ensure_tpch_db(args.db, sf=0.05)
        sql = task.naive_buggy_rewrite if args.mode == "naive" else task.golden_rewrite
        ver = verify_sql_rewrite(task.slow_sql, sql, db, ordered=task.ordered)
        print(json.dumps(ver.to_dict(), indent=2, ensure_ascii=False))
        return 0 if ver.equiv_ok else 1
    if args.cmd == "report":
        data = json.loads(args.results.read_text(encoding="utf-8"))
        write_html_report(data, args.output)
        print(f"Wrote report to {args.output}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
