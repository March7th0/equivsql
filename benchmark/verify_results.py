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
    if len(trials) < args.expected_min:
        print(f"ERROR: expected >= {args.expected_min} trials, got {len(trials)}", file=sys.stderr)
        return 1
    seen: set[str] = set()
    for t in trials:
        tid = str(t.get("trial_id", ""))
        if not tid or tid in seen:
            print(f"ERROR: duplicate/empty trial_id: {tid!r}", file=sys.stderr)
            return 1
        seen.add(tid)
        if t.get("status") != "completed" or int(t.get("total_tokens", 0)) <= 0:
            print(f"ERROR: invalid trial: {tid}", file=sys.stderr)
            return 1
        tm = list(t.get("turn_models", []))
        ta = list(t.get("turn_actual_models", []))
        for m in tm:
            if not str(m).startswith("minimax/") or "custom_provider" in str(m):
                print(f"ERROR: disallowed model {m!r} in {tid}", file=sys.stderr)
                return 1
        if ta and ta != tm:
            print(f"ERROR: silent fallback in {tid}: {tm} != {ta}", file=sys.stderr)
            return 1
    rec = compute_summary(trials)
    st = bundle.get("summary", {})
    if rec["total_trials"] != st.get("total_trials") or rec["total_tokens"] != st.get("total_tokens"):
        print("ERROR: summary mismatch", file=sys.stderr)
        return 1
    print(f"VERIFY_RESULTS_OK trials={len(trials)} tokens={rec['total_tokens']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
