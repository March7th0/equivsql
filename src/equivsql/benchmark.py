"""EquivSQL benchmark harness: 3 arms × 3 native configs × 28 dual-track TPC-H tasks × 2 repeats = 504 trials."""

from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from equivsql.db import ensure_tpch_db
from equivsql.oracle import SQLVerdict, verify_sql_rewrite
from equivsql.runner import McodeExecRunner, TurnResult, extract_sql
from equivsql.stats import compute_summary
from equivsql.tasks import ALL_TASKS, SQLTask

__all__ = ["ARMS", "CONFIGS", "ModelConfig", "run_benchmark"]


@dataclass(frozen=True)
class ModelConfig:
    name: str
    model: str
    effort: str | None = None


CONFIGS: tuple[ModelConfig, ...] = (
    ModelConfig("minimax-m3.1-flash", "minimax/MiniMax-M3.1-Flash", None),
    ModelConfig("minimax-m4-low", "minimax/MiniMax-M4", "low"),
    ModelConfig("minimax-m4-high", "minimax/MiniMax-M4", "high"),
)

ARMS: tuple[str, ...] = (
    "one-shot",
    "sample-test-feedback",
    "cex-db-feedback",
)

_INITIAL_PROMPT = """Rewrite the following DuckDB SQL query on the official TPC-H schema to eliminate anti-patterns and improve execution performance while remaining **100% semantically equivalent** across ALL possible SQL inputs (including `NULL`s, duplicates/bag multiplicity, empty groups, boundary dates, negative values, and tied sort keys).

## Task: {title_en} (`{task_id}`)
{hint}

## Original SQL
```sql
{slow_sql}
```

## Rules
1. Output ONE ```sql block containing a single read-only `SELECT`/`WITH` query.
2. Do NOT output an identical no-op rewrite; genuinely optimize/simplify the query structure.
3. Preserve exact bag multiplicity (unless the original uses `DISTINCT`), exact `NULL` vs `0` semantics, and exact edge-case behavior.
4. Do not invoke shell commands or edit workspace files.
"""

_SAMPLE_FEEDBACK_PROMPT = """Your previous SQL rewrite was tested on a clean TPC-H database (`sf=0.05`).

- Clean TPC-H equivalence: `{sample_status}`
- Detail: {reason}
- Measured speedup: `{speedup_x:.2f}x`

If it failed, fix it. Otherwise confirm or refine the optimization and output ONE ```sql block.
"""

_CEX_FEEDBACK_PROMPT = """Your previous SQL rewrite **DIVERGED** from the original query!

- Clean TPC-H equivalence: `{sample_status}` (clean TPC-H often misses 3VL/NULL/duplicate/boundary bugs!)
- Failing DB: `{failing_db}`
- Divergence: {reason}
- Original output sample: `{orig_rows}`
- Your output sample: `{cand_rows}`
- Minimal `ddmin`-shrunk counterexample tables:
```json
{shrunk_json}
```

Fix the semantic bug while keeping the rewrite optimized, and output ONE ```sql block.
"""


def _safe_compact_json(tables: dict[str, list[list[Any]]], max_rows: int = 6) -> str:
    clipped = {k: rows[:max_rows] for k, rows in tables.items()}
    return json.dumps(clipped, ensure_ascii=False)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _run_one_trial(
    cfg: ModelConfig,
    task: SQLTask,
    arm: str,
    repeat: int,
    tpch_db_path: Path,
    raw_dir: Path,
    prompt_cwd: Path,
    runner: McodeExecRunner,
    worker_sem: threading.Semaphore,
    *,
    llm_timeout_s: int = 180,
) -> dict[str, Any]:
    max_turns = 1 if arm == "one-shot" else 3
    trial_id = f"{cfg.name}__{task.task_id}__{arm}__r{repeat}"

    session_id: str | None = None
    total_in = total_out = total_cache = total_tok = 0
    total_dur_ms = 0.0
    turns_log: list[dict[str, Any]] = []
    last_ver: SQLVerdict | None = None
    last_sql = ""

    for turn_idx in range(1, max_turns + 1):
        if turn_idx == 1:
            prompt = _INITIAL_PROMPT.format(
                title_en=task.title_en,
                task_id=task.task_id,
                hint=task.prompt_hint,
                slow_sql=task.slow_sql.strip(),
            )
            use_session: str | None = None
        elif arm == "sample-test-feedback":
            assert last_ver is not None
            prompt = _SAMPLE_FEEDBACK_PROMPT.format(
                sample_status="PASS" if last_ver.sample_ok else "FAIL",
                reason=last_ver.reason if not last_ver.sample_ok else "matched clean TPC-H sample",
                speedup_x=last_ver.speedup_x,
            )
            use_session = session_id
        else:
            assert last_ver is not None
            prompt = _CEX_FEEDBACK_PROMPT.format(
                sample_status="PASS" if last_ver.sample_ok else "FAIL",
                failing_db=last_ver.failing_db or "clean_tpch",
                reason=last_ver.reason,
                orig_rows=last_ver.orig_sample_rows,
                cand_rows=last_ver.cand_sample_rows,
                shrunk_json=_safe_compact_json(last_ver.shrunk_tables, max_rows=6),
            )
            use_session = session_id

        turn_res: TurnResult = runner.run_turn(
            prompt=prompt,
            model=cfg.model,
            session_id=use_session,
            cwd=prompt_cwd,
            timeout_s=llm_timeout_s,
            effort=cfg.effort,
        )
        total_in += turn_res.input_tokens
        total_out += turn_res.output_tokens
        total_cache += turn_res.cache_read_tokens
        total_tok += turn_res.total_tokens
        total_dur_ms += turn_res.duration_ms
        session_id = turn_res.session_id or session_id

        sql = extract_sql(turn_res.raw_output)
        last_sql = sql
        with worker_sem:
            ver = verify_sql_rewrite(
                task.slow_sql,
                sql,
                tpch_db_path,
                ordered=task.ordered,
                min_speedup=task.min_speedup,
                timing_repeats=3,
                shrink=(arm == "cex-db-feedback"),
            )
        last_ver = ver
        turns_log.append(
            {
                "turn": turn_idx,
                "model": cfg.model,
                "effort": cfg.effort,
                "actual_model": turn_res.actual_model,
                "total_tokens": turn_res.total_tokens,
                "sample_ok": ver.sample_ok,
                "equiv_ok": ver.equiv_ok,
                "sample_db_illusion": ver.sample_db_illusion,
                "speedup_x": ver.speedup_x,
                "failing_db": ver.failing_db,
            }
        )
        if arm == "sample-test-feedback" and ver.sample_ok and ver.safe_sql and not ver.noop_rewrite:
            break
        if arm == "cex-db-feedback" and ver.equiv_ok and ver.safe_sql and not ver.noop_rewrite:
            break

    assert last_ver is not None
    record: dict[str, Any] = {
        "trial_id": trial_id,
        "status": "completed",
        "config": cfg.name,
        "model": cfg.model,
        "effort": cfg.effort,
        "task_id": task.task_id,
        "category": task.category,
        "track": task.track,
        "arm": arm,
        "repeat": repeat,
        "safe_sql": last_ver.safe_sql,
        "noop_rewrite": last_ver.noop_rewrite,
        "sample_ok": last_ver.sample_ok,
        "equiv_ok": last_ver.equiv_ok,
        "sample_db_illusion": last_ver.sample_db_illusion,
        "verified_win": last_ver.verified_win,
        "orig_ms": last_ver.orig_ms,
        "cand_ms": last_ver.cand_ms,
        "speedup_x": last_ver.speedup_x,
        "failing_db": last_ver.failing_db,
        "reason": last_ver.reason[:360],
        "turns_used": len(turns_log),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "cache_read_tokens": total_cache,
        "total_tokens": total_tok,
        "duration_ms": round(total_dur_ms, 3),
        "turn_models": [t["model"] for t in turns_log],
        "turn_actual_models": [t["actual_model"] for t in turns_log],
        "final_sql": last_sql[:2000],
        "turns": turns_log,
    }
    _atomic_write_json(raw_dir / f"{trial_id}.json", record)
    return record


def build_featured_illusions(tpch_db_path: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for task in ALL_TASKS:
        ver = verify_sql_rewrite(
            task.slow_sql,
            task.naive_buggy_rewrite,
            tpch_db_path,
            ordered=task.ordered,
            timing_repeats=1,
            shrink=True,
            check_speedup=False,
        )
        items.append(
            {
                "task_id": task.task_id,
                "category": task.category,
                "title_zh": task.title_zh,
                "title_en": task.title_en,
                "slow_sql": task.slow_sql.strip(),
                "naive_sql": task.naive_buggy_rewrite.strip(),
                "golden_sql": task.golden_rewrite.strip(),
                "failing_db": ver.failing_db,
                "reason": ver.reason,
                "orig_rows": ver.orig_sample_rows,
                "cand_rows": ver.cand_sample_rows,
                "shrunk_tables": ver.shrunk_tables,
            }
        )
    return items


def run_benchmark(
    results_dir: Path,
    *,
    configs: tuple[ModelConfig, ...] = CONFIGS,
    arms: tuple[str, ...] = ARMS,
    tasks: tuple[SQLTask, ...] = ALL_TASKS,
    repeats: int = 2,
    llm_concurrency: int = 6,
    worker_concurrency: int = 3,
    resume: bool = True,
    llm_timeout_s: int = 180,
) -> dict[str, Any]:
    raw_dir = results_dir / "raw"
    tmp_dir = results_dir / "tmp"
    prompt_cwd = tmp_dir / "mcode_cwd"
    raw_dir.mkdir(parents=True, exist_ok=True)
    prompt_cwd.mkdir(parents=True, exist_ok=True)

    tpch_db = ensure_tpch_db(tmp_dir / "tpch_sf005.duckdb", sf=0.05)
    runner = McodeExecRunner()
    worker_sem = threading.Semaphore(max(1, worker_concurrency))

    work: list[tuple[ModelConfig, SQLTask, str, int]] = []
    cached: list[dict[str, Any]] = []
    for cfg in configs:
        for task in tasks:
            for arm in arms:
                for r in range(1, repeats + 1):
                    out_file = raw_dir / f"{cfg.name}__{task.task_id}__{arm}__r{r}.json"
                    if resume and out_file.is_file():
                        try:
                            rec = json.loads(out_file.read_text(encoding="utf-8"))
                            if rec.get("status") == "completed" and rec.get("trial_id"):
                                rec.setdefault("track", task.track)
                                cached.append(rec)
                                continue
                        except (json.JSONDecodeError, OSError):
                            pass
                    work.append((cfg, task, arm, r))

    total_expected = len(cached) + len(work)
    print(
        f"[equivsql] total={total_expected} cached={len(cached)} pending={len(work)} "
        f"llm_conc={llm_concurrency} worker_conc={worker_concurrency}",
        flush=True,
    )

    records: list[dict[str, Any]] = list(cached)
    errors: list[str] = []
    done = len(cached)
    auth_abort = threading.Event()
    t0 = time.perf_counter()

    def _run_item(it: tuple[ModelConfig, SQLTask, str, int]) -> dict[str, Any]:
        if auth_abort.is_set():
            raise RuntimeError("aborted due to auth error")
        return _run_one_trial(
            it[0], it[1], it[2], it[3], tpch_db, raw_dir, prompt_cwd, runner, worker_sem, llm_timeout_s=llm_timeout_s
        )

    if work:
        with ThreadPoolExecutor(max_workers=max(1, llm_concurrency)) as pool:
            futs = {pool.submit(_run_item, it): it for it in work}
            for fut in as_completed(futs):
                cfg, task, arm, r = futs[fut]
                try:
                    rec = fut.result()
                    records.append(rec)
                    done += 1
                    if done % 10 == 0 or done == total_expected or total_expected <= 6:
                        print(
                            f"[equivsql] {done}/{total_expected} "
                            f"({cfg.name} | {task.task_id} | {arm} r{r} -> "
                            f"eq={rec['equiv_ok']} ill={rec['sample_db_illusion']} "
                            f"spd={rec['speedup_x']:.2f}x tok={rec['total_tokens']}) "
                            f"elapsed={time.perf_counter() - t0:.1f}s",
                            flush=True,
                        )
                except Exception as exc:  # noqa: BLE001
                    msg = f"{cfg.name}__{task.task_id}__{arm}__r{r}: {exc}"
                    errors.append(msg)
                    print(f"[equivsql][ERROR] {msg}", flush=True)
                    if "authentication required" in str(exc).lower():
                        auth_abort.set()

    records.sort(key=lambda r: str(r.get("trial_id", "")))
    summary = compute_summary(records)
    featured = build_featured_illusions(tpch_db)
    bundle = {
        "schema_version": 1,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "expected_trials": total_expected,
        "completed_trials": len(records),
        "error_count": len(errors),
        "errors": errors[:25],
        "summary": summary,
        "featured": featured,
        "trials": [{k: v for k, v in r.items() if k != "turns"} for r in records],
    }
    _atomic_write_json(results_dir / "results.json", bundle)
    return bundle
