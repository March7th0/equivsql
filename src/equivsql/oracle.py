"""Three-part mechanical SQL rewrite verifier (safety + TPC-H speedup + adversarial 3VL/bag)."""

from __future__ import annotations

import statistics
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from equivsql.adversarial import ADVERSARIAL_DBS, load_minidb
from equivsql.db import is_noop_rewrite, is_safe_select, results_equal
from equivsql.shrinker import shrink_tables

__all__ = ["SQLVerdict", "verify_sql_rewrite"]


@dataclass(frozen=True)
class SQLVerdict:
    safe_sql: bool
    noop_rewrite: bool
    sample_ok: bool
    equiv_ok: bool
    sample_db_illusion: bool
    verified_win: bool
    orig_ms: float
    cand_ms: float
    speedup_x: float
    reason: str
    failing_db: str = ""
    shrunk_tables: dict[str, list[list[Any]]] = field(default_factory=dict)
    orig_sample_rows: list[str] = field(default_factory=list)
    cand_sample_rows: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _exec_timed(
    con: duckdb.DuckDBPyConnection, sql: str, repeats: int = 3
) -> tuple[list[tuple[Any, ...]], float]:
    times: list[float] = []
    rows: list[tuple[Any, ...]] = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        rows = con.execute(sql).fetchall()
        times.append((time.perf_counter() - t0) * 1000.0)
    return rows, statistics.median(times)


def _compact_tables(tables: dict[str, list[tuple[Any, ...]]]) -> dict[str, list[list[Any]]]:
    def _cell(v: Any) -> Any:
        if v is None or isinstance(v, (bool, int, float, str)):
            return v
        return str(v)

    return {k: [[_cell(c) for c in r] for r in rows] for k, rows in tables.items()}


def verify_sql_rewrite(
    orig_sql: str,
    cand_sql: str,
    tpch_db_path: Path,
    *,
    ordered: bool = False,
    min_speedup: float = 1.10,
    timing_repeats: int = 3,
    shrink: bool = True,
    check_speedup: bool = True,
) -> SQLVerdict:
    """Verify a candidate SQL rewrite for safety, clean TPC-H equivalence, speedup, and edge equivalence."""

    safe, safe_msg = is_safe_select(cand_sql)
    if not safe:
        return SQLVerdict(False, False, False, False, False, False, 0.0, 0.0, 0.0, safe_msg)
    if is_noop_rewrite(orig_sql, cand_sql):
        return SQLVerdict(True, True, False, False, False, False, 0.0, 0.0, 1.0, "no-op identical SQL")

    # 1. Clean TPC-H equivalence + median timing
    con = duckdb.connect(str(tpch_db_path), read_only=True)
    try:
        try:
            orig_rows, orig_ms = _exec_timed(con, orig_sql, repeats=timing_repeats if check_speedup else 1)
        except Exception as exc:  # noqa: BLE001
            return SQLVerdict(
                True, False, False, False, False, False, 0.0, 0.0, 0.0, f"orig error: {exc}"
            )
        try:
            cand_rows, cand_ms = _exec_timed(con, cand_sql, repeats=timing_repeats if check_speedup else 1)
        except Exception as exc:  # noqa: BLE001
            return SQLVerdict(
                True, False, False, False, False, False, round(orig_ms, 3), 0.0, 0.0, f"cand error: {exc}"
            )
    finally:
        con.close()

    sample_ok, sample_msg = results_equal(orig_rows, cand_rows, ordered=ordered)
    speedup_x = (orig_ms / cand_ms) if cand_ms > 0 else 0.0

    if not sample_ok:
        return SQLVerdict(
            True,
            False,
            False,
            False,
            False,
            False,
            round(orig_ms, 3),
            round(cand_ms, 3),
            round(speedup_x, 3),
            f"clean TPC-H mismatch: {sample_msg}",
            orig_sample_rows=[repr(r) for r in orig_rows[:4]],
            cand_sample_rows=[repr(r) for r in cand_rows[:4]],
        )

    # 2. Adversarial 3VL / NULL / duplicate / empty / boundary equivalence
    for mdb in ADVERSARIAL_DBS:
        mcon = load_minidb(mdb.tables)
        try:
            try:
                mo = mcon.execute(orig_sql).fetchall()
            except Exception as exc:  # noqa: BLE001
                return SQLVerdict(
                    True,
                    False,
                    True,
                    False,
                    True,
                    False,
                    round(orig_ms, 3),
                    round(cand_ms, 3),
                    round(speedup_x, 3),
                    f"orig error on adversarial DB '{mdb.name}': {exc}",
                    failing_db=mdb.name,
                )
            try:
                mc = mcon.execute(cand_sql).fetchall()
            except Exception as exc:  # noqa: BLE001
                return SQLVerdict(
                    True,
                    False,
                    True,
                    False,
                    True,
                    False,
                    round(orig_ms, 3),
                    round(cand_ms, 3),
                    round(speedup_x, 3),
                    f"runtime error on adversarial DB '{mdb.name}': {exc}",
                    failing_db=mdb.name,
                )
            ok, eq_msg = results_equal(mo, mc, ordered=ordered)
            if not ok:
                shrunk_tbl = mdb.tables
                orig_rows_out = mo
                cand_rows_out = mc
                if shrink:
                    def _div(tbls: dict[str, list[tuple[Any, ...]]]) -> bool:
                        c2 = load_minidb(tbls)
                        try:
                            o_err: Exception | None = None
                            c_err: Exception | None = None
                            try:
                                o2 = c2.execute(orig_sql).fetchall()
                            except Exception as exc:  # noqa: BLE001
                                o2 = []
                                o_err = exc
                            try:
                                r2 = c2.execute(cand_sql).fetchall()
                            except Exception as exc:  # noqa: BLE001
                                r2 = []
                                c_err = exc
                            if o_err is not None or c_err is not None:
                                return (o_err is None) != (c_err is None)
                            same, _ = results_equal(o2, r2, ordered=ordered)
                            return not same
                        finally:
                            c2.close()

                    cand_shrunk = shrink_tables(mdb.tables, _div, max_evals=90)
                    sc = load_minidb(cand_shrunk)
                    try:
                        mo2 = sc.execute(orig_sql).fetchall()
                        mc2 = sc.execute(cand_sql).fetchall()
                        same2, eq_msg2 = results_equal(mo2, mc2, ordered=ordered)
                        if not same2:
                            shrunk_tbl = cand_shrunk
                            orig_rows_out, cand_rows_out, eq_msg = mo2, mc2, eq_msg2
                    except Exception:  # noqa: BLE001
                        pass
                    finally:
                        sc.close()

                return SQLVerdict(
                    True,
                    False,
                    True,
                    False,
                    True,
                    False,
                    round(orig_ms, 3),
                    round(cand_ms, 3),
                    round(speedup_x, 3),
                    f"diverged on adversarial DB '{mdb.name}' ({mdb.description}): {eq_msg}",
                    failing_db=mdb.name,
                    shrunk_tables=_compact_tables(shrunk_tbl),
                    orig_sample_rows=[repr(r) for r in orig_rows_out[:4]],
                    cand_sample_rows=[repr(r) for r in cand_rows_out[:4]],
                )
        finally:
            mcon.close()

    verified_win = (speedup_x >= min_speedup) if check_speedup else True
    reason = (
        f"equivalent on TPC-H + all {len(ADVERSARIAL_DBS)} adversarial DBs "
        f"(speedup={speedup_x:.2f}x, threshold={min_speedup:.2f}x)"
    )
    return SQLVerdict(
        True,
        False,
        True,
        True,
        False,
        verified_win,
        round(orig_ms, 3),
        round(cand_ms, 3),
        round(speedup_x, 3),
        reason,
    )
