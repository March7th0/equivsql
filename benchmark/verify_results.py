"""Mechanical integrity verifier for EquivSQL `benchmark/results/results.json`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from equivsql.stats import compute_summary  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--results", type=Path, default=REPO_ROOT / "benchmark" / "results" / "results.json"
    )
    parser.add_argument("--expected-min", type=int, default=504)
    args = parser.parse_args()

    if not args.results.is_file():
        print(f"ERROR: missing results file: {args.results}", file=sys.stderr)
        return 1
    bundle = json.loads(args.results.read_text(encoding="utf-8"))
    trials = list(bundle.get("trials", []))
    if int(bundle.get("error_count", -1)) != 0 or list(bundle.get("errors") or []):
        print("ERROR: non-zero error_count or non-empty errors list", file=sys.stderr)
        return 1
    if len(trials) != args.expected_min or int(bundle.get("completed_trials", -1)) != len(trials):
        print(f"ERROR: expected exact {args.expected_min} trials, got {len(trials)}", file=sys.stderr)
        return 1
    seen: set[str] = set()
    seen_cells: set[tuple[str, str, str, int]] = set()
    for t in trials:
        tid = str(t.get("trial_id", ""))
        if not tid or tid in seen:
            print(f"ERROR: duplicate/empty trial_id: {tid!r}", file=sys.stderr)
            return 1
        seen.add(tid)
        cell = (
            str(t.get("config", "")),
            str(t.get("task_id", "")),
            str(t.get("arm", "")),
            int(t.get("repeat", -1)),
        )
        if cell in seen_cells or not all(cell[:3]) or cell[3] <= 0:
            print(f"ERROR: invalid or duplicate grid cell {cell!r} in {tid}", file=sys.stderr)
            return 1
        seen_cells.add(cell)
        if t.get("status") != "completed":
            print(f"ERROR: non-completed trial: {tid}", file=sys.stderr)
            return 1
        tin, tout, tcache, ttot = (
            t.get("input_tokens"),
            t.get("output_tokens"),
            t.get("cache_read_tokens"),
            t.get("total_tokens"),
        )
        if any(type(v) is not int or v < 0 for v in (tin, tout, tcache, ttot)) or ttot <= 0:
            print(f"ERROR: invalid token types/values in {tid}", file=sys.stderr)
            return 1
        if tin + tout + tcache != ttot:
            print(
                f"ERROR: token arithmetic mismatch in {tid}: {tin}+{tout}+{tcache}!={ttot}",
                file=sys.stderr,
            )
            return 1
        if bool(t.get("sample_db_illusion")) != (bool(t.get("sample_ok")) and not bool(t.get("equiv_ok"))):
            print(f"ERROR: sample_db_illusion invariant mismatch in {tid}", file=sys.stderr)
            return 1
        tm = list(t.get("turn_models") or [])
        ta = list(t.get("turn_actual_models") or [])
        if not tm or not ta:
            print(f"ERROR: missing turn model provenance in {tid}", file=sys.stderr)
            return 1
        for m in tm:
            if not str(m).startswith("minimax/") or "custom_provider" in str(m):
                print(f"ERROR: disallowed model {m!r} in {tid}", file=sys.stderr)
                return 1
        if ta != tm:
            print(f"ERROR: silent fallback in {tid}: {tm} != {ta}", file=sys.stderr)
            return 1
    rec = compute_summary(trials)
    st = bundle.get("summary", {})
    if rec != st:
        print("ERROR: full summary mismatch between recomputed and stored bundle", file=sys.stderr)
        return 1
    print(f"VERIFY_RESULTS_OK trials={len(trials)} tokens={rec['total_tokens']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
