"""Row-level delta-debugging (`ddmin`) counterexample shrinker for SQL divergences."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

__all__ = ["shrink_tables"]

Tables = dict[str, list[tuple[Any, ...]]]


def shrink_tables(
    tables: Tables,
    still_diverges: Callable[[Tables], bool],
    *,
    max_evals: int = 120,
) -> Tables:
    """Shrink failing adversarial tables to a minimal witness preserving SQL divergence."""

    items: list[tuple[str, tuple[Any, ...]]] = [
        (tname, row) for tname, rows in tables.items() for row in rows
    ]
    if not items or not still_diverges(tables):
        return tables

    def _rebuild(subset: list[tuple[str, tuple[Any, ...]]]) -> Tables:
        out: Tables = {t: [] for t in tables}
        for tname, row in subset:
            out[tname].append(row)
        return out

    current = items
    evals = 1
    n = 2
    while len(current) >= 2 and evals < max_evals:
        chunk_size = max(1, (len(current) + n - 1) // n)
        reduced = False
        start = 0
        while start < len(current) and evals < max_evals:
            cand = current[:start] + current[start + chunk_size :]
            start += chunk_size
            evals += 1
            if still_diverges(_rebuild(cand)):
                current = cand
                n = max(n - 1, 2)
                reduced = True
                break
        if not reduced:
            if n >= len(current):
                break
            n = min(n * 2, len(current))
    return _rebuild(current)
