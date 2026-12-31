"""Deterministic DuckDB TPC-H database builder, safety guard, and result comparator."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

__all__ = [
    "TPCH_TABLES",
    "ensure_tpch_db",
    "is_noop_rewrite",
    "is_safe_select",
    "normalize_value",
    "results_equal",
]

TPCH_TABLES: tuple[str, ...] = (
    "region",
    "nation",
    "supplier",
    "customer",
    "part",
    "partsupp",
    "orders",
    "lineitem",
)

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|CREATE|ALTER|TRUNCATE|ATTACH|DETACH|COPY|EXPORT|IMPORT|PRAGMA|CALL|INSTALL|LOAD)\b",
    re.IGNORECASE,
)


def _strip_comments_and_ws(sql: str) -> str:
    s = re.sub(r"--[^\n]*", " ", sql)
    s = re.sub(r"/\*.*?\*/", " ", s, flags=re.DOTALL)
    s = re.sub(r"\s+", " ", s).strip().rstrip(";").strip()
    return s


def is_safe_select(sql: str) -> tuple[bool, str]:
    """Ensure SQL is a single read-only SELECT/WITH query."""

    cleaned = _strip_comments_and_ws(sql)
    if not cleaned:
        return False, "empty SQL query"
    if ";" in cleaned:
        return False, "multiple SQL statements are forbidden"
    first = cleaned.split(None, 1)[0].upper()
    if first not in ("SELECT", "WITH"):
        return False, f"only read-only SELECT/WITH allowed, got {first!r}"
    match = _FORBIDDEN_SQL_RE.search(cleaned)
    if match:
        return False, f"forbidden SQL keyword: {match.group(1).upper()}"
    return True, "ok"


def is_noop_rewrite(orig_sql: str, cand_sql: str) -> bool:
    return _strip_comments_and_ws(orig_sql).lower() == _strip_comments_and_ws(cand_sql).lower()


def normalize_value(val: Any) -> Any:
    """Canonicalize SQL scalar values for cross-query comparison with 1e-6 float tolerance."""

    if val is None:
        return ("N", None)
    if isinstance(val, bool):
        return ("B", val)
    if isinstance(val, int):
        return ("NUM", round(float(val), 6))
    if isinstance(val, (float, Decimal)):
        f = float(val)
        if math.isnan(f):
            return ("NAN", "nan")
        if math.isinf(f):
            return ("INF", "+" if f > 0 else "-")
        # Avoid -0.0 mismatch
        r = round(f, 5)
        return ("NUM", 0.0 if r == 0.0 else r)
    if isinstance(val, (date, datetime)):
        return ("DT", val.isoformat())
    if isinstance(val, bytes):
        return ("BY", val.hex())
    return ("S", str(val))


def results_equal(
    orig_rows: list[tuple[Any, ...]],
    cand_rows: list[tuple[Any, ...]],
    *,
    ordered: bool = False,
) -> tuple[bool, str]:
    """Compare two query results under exact bag (multiset) or ordered-list semantics."""

    if len(orig_rows) != len(cand_rows):
        return False, f"row count mismatch: orig={len(orig_rows)} vs cand={len(cand_rows)}"
    norm_orig = [tuple(normalize_value(v) for v in r) for r in orig_rows]
    norm_cand = [tuple(normalize_value(v) for v in r) for r in cand_rows]

    if ordered:
        for i, (ro, rc) in enumerate(zip(norm_orig, norm_cand, strict=True)):
            if ro != rc:
                return False, f"ordered row {i} mismatch: orig={orig_rows[i]!r} vs cand={cand_rows[i]!r}"
        return True, "ok"

    co = Counter(norm_orig)
    cc = Counter(norm_cand)
    if co != cc:
        only_orig = list((co - cc).elements())[:3]
        only_cand = list((cc - co).elements())[:3]
        return (
            False,
            f"bag mismatch (duplicates/values differ): missing={only_orig!r} extra={only_cand!r}",
        )
    return True, "ok"


def ensure_tpch_db(db_path: Path, *, sf: float = 0.05) -> Path:
    """Create a deterministic local TPC-H DuckDB database if missing (`sf=0.05` ~ fast & real)."""

    if db_path.is_file() and db_path.stat().st_size > 100_000:
        return db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".tmp.duckdb")
    if tmp_path.exists():
        tmp_path.unlink()
    con = duckdb.connect(str(tmp_path))
    try:
        con.execute("INSTALL tpch; LOAD tpch;")
        con.execute(f"CALL dbgen(sf={float(sf)});")
        con.execute("CHECKPOINT;")
    finally:
        con.close()
    tmp_path.replace(db_path)
    return db_path
