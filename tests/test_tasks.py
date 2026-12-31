"""Mandatory self-audit of all 16 EquivSQL TPC-H tasks on real DuckDB + 12 adversarial DBs."""

from __future__ import annotations

from pathlib import Path

import pytest

from equivsql.db import ensure_tpch_db
from equivsql.oracle import verify_sql_rewrite
from equivsql.tasks import ALL_TASKS, SQLTask


@pytest.fixture(scope="module")
def tpch_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_file = tmp_path_factory.mktemp("tpch") / "tpch_sf001.duckdb"
    return ensure_tpch_db(db_file, sf=0.01)


def test_task_count_and_unique_ids() -> None:
    assert len(ALL_TASKS) == 28
    assert len({t.task_id for t in ALL_TASKS}) == 28
    hard = [t for t in ALL_TASKS if t.track == "hard_nohint"]
    ctrl = [t for t in ALL_TASKS if t.track == "hinted_control"]
    assert len(hard) == 12
    assert len(ctrl) == 16
    for t in hard:
        low = t.prompt_hint.lower()
        for banned in ("null", "duplicate", "tie", "empty", "bag", "3vl"):
            assert banned not in low, f"hint leakage ({banned!r}) in {t.task_id}"


@pytest.mark.parametrize("task", ALL_TASKS, ids=[t.task_id for t in ALL_TASKS])
def test_naive_diverges_and_golden_is_equiv(task: SQLTask, tpch_db: Path) -> None:
    v_naive = verify_sql_rewrite(
        task.slow_sql,
        task.naive_buggy_rewrite,
        tpch_db,
        ordered=task.ordered,
        timing_repeats=1,
        shrink=True,
        check_speedup=False,
    )
    assert v_naive.equiv_ok is False, f"{task.task_id} naive unexpectedly passed all 12 adversarial DBs!"

    v_gold = verify_sql_rewrite(
        task.slow_sql,
        task.golden_rewrite,
        tpch_db,
        ordered=task.ordered,
        timing_repeats=1,
        shrink=False,
        check_speedup=False,
    )
    assert v_gold.sample_ok is True, f"{task.task_id} golden failed clean TPC-H: {v_gold.reason}"
    assert v_gold.equiv_ok is True, f"{task.task_id} golden failed adversarial DB: {v_gold.reason}"
    assert v_gold.sample_db_illusion is False
