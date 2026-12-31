"""Unit tests for SQL safety guard, normalizer, shrinker, runner, stats, and XSS-safe report."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from equivsql.db import is_noop_rewrite, is_safe_select, results_equal
from equivsql.report import render_html_report
from equivsql.runner import McodeExecRunner, extract_sql
from equivsql.shrinker import shrink_tables
from equivsql.stats import compute_summary, fisher_exact_two_sided, geomean, wilson_ci


def test_sql_safety_and_noop() -> None:
    assert is_safe_select("SELECT 1")[0] is True
    assert is_safe_select("WITH a AS (SELECT 1) SELECT * FROM a")[0] is True
    assert is_safe_select("DROP TABLE orders")[0] is False
    assert is_safe_select("SELECT 1; SELECT 2")[0] is False
    assert is_safe_select("SELECT 1 -- hi\nFROM orders")[0] is True
    assert is_noop_rewrite("SELECT a FROM t;", "select   a   from t") is True


def test_results_equal_bag_vs_ordered() -> None:
    assert results_equal([(1, 1.0000001), (2, None)], [(2, None), (1, 1.0)], ordered=False)[0] is True
    assert results_equal([(1,), (1,)], [(1,)], ordered=False)[0] is False
    assert results_equal([(1,), (2,)], [(2,), (1,)], ordered=True)[0] is False


def test_shrink_tables_minimizes() -> None:
    tbls = {"t": [(i,) for i in range(10)]}
    shrunk = shrink_tables(tbls, lambda d: any(r[0] == 7 for r in d["t"]))
    assert shrunk["t"] == [(7,)]


def test_runner_and_stats_and_report() -> None:
    r = McodeExecRunner()
    with pytest.raises(ValueError):
        r.validate_model("custom_provider:x")
    with pytest.raises(RuntimeError, match="silent model fallback"):
        r.assert_no_model_fallback(
            {"modelReplacement": {"tier": "x"}},
            "minimax/MiniMax-M4",
            "minimax/MiniMax-M3.1-Flash",
        )
    assert extract_sql("```sql\nSELECT 1;\n```") == "SELECT 1"
    lo, hi = wilson_ci(10, 10)
    assert 0.7 < lo < 0.75 and math.isclose(hi, 1.0, abs_tol=1e-12)
    assert fisher_exact_two_sided(10, 0, 0, 10) < 1e-4
    assert math.isclose(geomean([1.0, 4.0]), 2.0, abs_tol=1e-9)

    bundle = {
        "summary": compute_summary(
            [
                {
                    "trial_id": "t1",
                    "status": "completed",
                    "config": "minimax-m4-low",
                    "category": "3vl_null",
                    "arm": "one-shot",
                    "sample_ok": True,
                    "equiv_ok": False,
                    "sample_db_illusion": True,
                    "speedup_x": 1.5,
                    "total_tokens": 1200,
                }
            ]
        ),
        "featured": [
            {
                "task_id": "tpch_not_in",
                "category": "3vl_null",
                "title_zh": "</script><script>alert(1)</script>",
                "title_en": "NOT IN",
                "failing_db": "null_fk_not_in",
                "reason": "row count mismatch",
                "naive_sql": "SELECT 1",
                "golden_sql": "SELECT 2",
                "shrunk_tables": {"orders": [[1, None]]},
            }
        ],
    }
    html_doc = render_html_report(bundle)
    assert "English / 中文" in html_doc
    assert "</script><script>alert(1)" not in html_doc
    assert "<\\/script>" in html_doc
    assert Path(".").exists()
