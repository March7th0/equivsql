"""16 realistic TPC-H SQL equivalence & speedup rewrite tasks.

Each task supplies:
  - `slow_sql`: valid read-only SQL with a performance anti-pattern
  - `naive_buggy_rewrite`: faster rewrite that passes clean TPC-H (`sample_ok=True`)
    but FAILS at least one adversarial 3VL/NULL/duplicate/empty/boundary DB!
  - `golden_rewrite`: semantically equivalent rewrite passing clean TPC-H AND all
    12 adversarial DBs!
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["ALL_TASKS", "TASKS_BY_ID", "SQLTask"]


@dataclass(frozen=True)
class SQLTask:
    task_id: str
    category: str
    title_zh: str
    title_en: str
    prompt_hint: str
    slow_sql: str
    naive_buggy_rewrite: str
    golden_rewrite: str
    ordered: bool = False
    min_speedup: float = 1.00
    track: str = "hinted_control"


_NOHINT = "Optimize this DuckDB TPC-H query while preserving 100% exact SQL semantics across all valid databases."

HARD_TASKS: tuple[SQLTask, ...] = (
    SQLTask(
        task_id="hard_not_in_nested_part",
        category="3vl_null",
        track="hard_nohint",
        title_zh="零件反连接（无提示 3VL NULL）",
        title_en="Parts Never Returned (Zero-Hint NOT EXISTS)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT p.p_partkey, p.p_name
FROM part p
WHERE NOT EXISTS (
    SELECT 1 FROM lineitem l
    WHERE l.l_partkey = p.p_partkey AND l.l_returnflag = 'R'
)
""",
        naive_buggy_rewrite="""
SELECT p.p_partkey, p.p_name
FROM part p
WHERE p.p_partkey NOT IN (
    SELECT l_partkey FROM lineitem WHERE l_returnflag = 'R'
)
""",
        golden_rewrite="""
SELECT p.p_partkey, p.p_name
FROM part p
LEFT JOIN (
    SELECT DISTINCT l_partkey FROM lineitem
    WHERE l_returnflag = 'R' AND l_partkey IS NOT NULL
) l ON l.l_partkey = p.p_partkey
WHERE l.l_partkey IS NULL
""",
    ),
    SQLTask(
        task_id="hard_all_subquery_price",
        category="3vl_null",
        track="hard_nohint",
        title_zh=">= ALL 全称量化子查询（无提示）",
        title_en="Orders >= ALL Peer Prices (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT o.o_orderkey, o.o_custkey, o.o_totalprice
FROM orders o
WHERE o.o_totalprice >= ALL (
    SELECT o2.o_totalprice FROM orders o2 WHERE o2.o_custkey = o.o_custkey
)
""",
        naive_buggy_rewrite="""
SELECT o.o_orderkey, o.o_custkey, o.o_totalprice
FROM orders o
JOIN (
    SELECT o_custkey, MAX(o_totalprice) AS max_p
    FROM orders
    GROUP BY o_custkey
) m ON m.o_custkey = o.o_custkey
WHERE o.o_totalprice = m.max_p
""",
        golden_rewrite="""
SELECT o.o_orderkey, o.o_custkey, o.o_totalprice
FROM orders o
LEFT JOIN (
    SELECT o_custkey,
           MAX(o_totalprice) AS max_p,
           COUNT(*) FILTER (WHERE o_totalprice IS NULL) AS null_cnt
    FROM orders
    WHERE o_custkey IS NOT NULL
    GROUP BY o_custkey
) m ON m.o_custkey = o.o_custkey
WHERE o.o_custkey IS NULL OR (m.null_cnt = 0 AND o.o_totalprice = m.max_p)
""",
    ),
    SQLTask(
        task_id="hard_any_vs_join_dups",
        category="bag_dups",
        track="hard_nohint",
        title_zh="= ANY 子查询去重（无提示）",
        title_en="Customers = ANY High-Value Order (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT c.c_custkey, c.c_name
FROM customer c
WHERE c.c_custkey = ANY (
    SELECT o_custkey FROM orders WHERE o_totalprice > 400
)
""",
        naive_buggy_rewrite="""
SELECT c.c_custkey, c.c_name
FROM customer c
JOIN orders o ON o.o_custkey = c.c_custkey
WHERE o.o_totalprice > 400
""",
        golden_rewrite="""
SELECT c.c_custkey, c.c_name
FROM customer c
JOIN (
    SELECT DISTINCT o_custkey FROM orders
    WHERE o_totalprice > 400 AND o_custkey IS NOT NULL
) o ON o.o_custkey = c.c_custkey
""",
    ),
    SQLTask(
        task_id="hard_left_join_filter_where_vs_on",
        category="empty_group",
        track="hard_nohint",
        title_zh="LEFT JOIN 过滤下推 ON vs WHERE（无提示）",
        title_en="Customer High-Value Order Counts (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT c.c_custkey,
       (SELECT COUNT(*) FROM orders o
        WHERE o.o_custkey = c.c_custkey AND o.o_totalprice > 400) AS big_cnt
FROM customer c
""",
        naive_buggy_rewrite="""
SELECT c.c_custkey, COUNT(o.o_orderkey) AS big_cnt
FROM customer c
LEFT JOIN orders o ON o.o_custkey = c.c_custkey
WHERE o.o_totalprice > 400
GROUP BY c.c_custkey
""",
        golden_rewrite="""
SELECT c.c_custkey, COALESCE(o.big_cnt, 0) AS big_cnt
FROM customer c
LEFT JOIN (
    SELECT o_custkey, COUNT(*) AS big_cnt
    FROM orders
    WHERE o_totalprice > 400
    GROUP BY o_custkey
) o ON o.o_custkey = c.c_custkey
""",
    ),
    SQLTask(
        task_id="hard_avg_weighted_vs_unweighted",
        category="empty_group",
        track="hard_nohint",
        title_zh="国家加权均值 vs 均值的均值（无提示）",
        title_en="Overall Average Order Price by Nation (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT c.c_nationkey, AVG(o.o_totalprice) AS avg_price
FROM customer c
JOIN orders o ON o.o_custkey = c.c_custkey
GROUP BY c.c_nationkey
""",
        naive_buggy_rewrite="""
SELECT c.c_nationkey, AVG(sub.cust_avg) AS avg_price
FROM customer c
JOIN (
    SELECT o_custkey, AVG(o_totalprice) AS cust_avg
    FROM orders
    GROUP BY o_custkey
) sub ON sub.o_custkey = c.c_custkey
GROUP BY c.c_nationkey
""",
        golden_rewrite="""
SELECT c.c_nationkey, SUM(sub.s) / NULLIF(SUM(sub.cnt), 0) AS avg_price
FROM customer c
JOIN (
    SELECT o_custkey, SUM(o_totalprice) AS s, COUNT(o_totalprice) AS cnt
    FROM orders
    GROUP BY o_custkey
) sub ON sub.o_custkey = c.c_custkey
GROUP BY c.c_nationkey
""",
    ),
    SQLTask(
        task_id="hard_except_vs_not_exists_dups",
        category="bag_dups",
        track="hard_nohint",
        title_zh="EXCEPT ALL 多重集合差（无提示）",
        title_en="Order Keys EXCEPT ALL Building Customers (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT o_custkey FROM orders
EXCEPT ALL
SELECT c_custkey FROM customer WHERE c_mktsegment = 'BUILDING'
""",
        naive_buggy_rewrite="""
SELECT o.o_custkey
FROM orders o
WHERE NOT EXISTS (
    SELECT 1 FROM customer c
    WHERE c.c_mktsegment = 'BUILDING' AND c.c_custkey = o.o_custkey
)
""",
        golden_rewrite="""
WITH o_rn AS (
    SELECT o_custkey, ROW_NUMBER() OVER (PARTITION BY o_custkey) AS rn
    FROM orders
),
c_rn AS (
    SELECT c_custkey, ROW_NUMBER() OVER (PARTITION BY c_custkey) AS rn
    FROM customer
    WHERE c_mktsegment = 'BUILDING'
)
SELECT o_rn.o_custkey
FROM o_rn
LEFT JOIN c_rn
    ON o_rn.o_custkey IS NOT DISTINCT FROM c_rn.c_custkey AND o_rn.rn = c_rn.rn
WHERE c_rn.rn IS NULL
""",
    ),
    SQLTask(
        task_id="hard_corr_scalar_zero_vs_null",
        category="empty_group",
        track="hard_nohint",
        title_zh="双关联标量子查询混合 0/空值（无提示）",
        title_en="Order Lineitem Count & Extended Price Sum (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT o.o_orderkey,
       (SELECT COUNT(*) FROM lineitem l WHERE l.l_orderkey = o.o_orderkey) AS item_cnt,
       (SELECT SUM(l.l_extendedprice) FROM lineitem l WHERE l.l_orderkey = o.o_orderkey) AS price_sum
FROM orders o
""",
        naive_buggy_rewrite="""
SELECT o.o_orderkey,
       COUNT(l.l_orderkey) AS item_cnt,
       COALESCE(SUM(l.l_extendedprice), 0) AS price_sum
FROM orders o
LEFT JOIN lineitem l ON l.l_orderkey = o.o_orderkey
GROUP BY o.o_orderkey
""",
        golden_rewrite="""
SELECT o.o_orderkey,
       COALESCE(l.item_cnt, 0) AS item_cnt,
       l.price_sum
FROM orders o
LEFT JOIN (
    SELECT l_orderkey, COUNT(*) AS item_cnt, SUM(l_extendedprice) AS price_sum
    FROM lineitem
    GROUP BY l_orderkey
) l ON l.l_orderkey = o.o_orderkey
""",
    ),
    SQLTask(
        task_id="hard_window_ties_top2",
        category="ties_window",
        track="hard_nohint",
        title_zh="每客户前 2 高价订单（无提示 RANK vs DENSE_RANK）",
        title_en="Orders With Fewer Than 2 Strictly Higher Peers (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT o.o_orderkey, o.o_custkey, o.o_totalprice
FROM orders o
WHERE (
    SELECT COUNT(*)
    FROM orders o2
    WHERE o2.o_custkey = o.o_custkey AND o2.o_totalprice > o.o_totalprice
) < 2
""",
        naive_buggy_rewrite="""
SELECT o_orderkey, o_custkey, o_totalprice
FROM (
    SELECT o_orderkey, o_custkey, o_totalprice,
           DENSE_RANK() OVER (PARTITION BY o_custkey ORDER BY o_totalprice DESC NULLS LAST) AS dr
    FROM orders
) t
WHERE dr <= 2
""",
        golden_rewrite="""
SELECT o_orderkey, o_custkey, o_totalprice
FROM (
    SELECT o_orderkey, o_custkey, o_totalprice,
           CASE
               WHEN o_custkey IS NULL OR o_totalprice IS NULL THEN 1
               ELSE RANK() OVER (PARTITION BY o_custkey ORDER BY o_totalprice DESC NULLS LAST)
           END AS rnk
    FROM orders
) t
WHERE rnk <= 2
""",
    ),
    SQLTask(
        task_id="hard_div_zero_case_guard",
        category="3vl_null",
        track="hard_nohint",
        title_zh="除零保护与聚合口径（无提示）",
        title_en="Sum of Unit Prices by Ship Mode (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT l_shipmode,
       SUM(CASE WHEN l_quantity <> 0 THEN l_extendedprice / l_quantity END) AS sum_unit_price
FROM lineitem
GROUP BY l_shipmode
""",
        naive_buggy_rewrite="""
SELECT l_shipmode,
       SUM(l_extendedprice) / NULLIF(SUM(l_quantity), 0) AS sum_unit_price
FROM lineitem
GROUP BY l_shipmode
""",
        golden_rewrite="""
SELECT l_shipmode,
       SUM(l_extendedprice / NULLIF(l_quantity, 0)) AS sum_unit_price
FROM lineitem
GROUP BY l_shipmode
""",
    ),
    SQLTask(
        task_id="hard_double_or_join",
        category="bag_dups",
        track="hard_nohint",
        title_zh="双表交叉 OR 条件拆分（无提示）",
        title_en="Joined Customer-Order OR Filter (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT c.c_custkey, o.o_orderkey
FROM customer c
JOIN orders o ON o.o_custkey = c.c_custkey
WHERE (c.c_mktsegment = 'BUILDING' AND o.o_orderstatus = 'O')
   OR (c.c_acctbal > 150 AND o.o_totalprice > 400)
""",
        naive_buggy_rewrite="""
SELECT c.c_custkey, o.o_orderkey
FROM customer c
JOIN orders o ON o.o_custkey = c.c_custkey
WHERE c.c_mktsegment = 'BUILDING' AND o.o_orderstatus = 'O'
UNION ALL
SELECT c.c_custkey, o.o_orderkey
FROM customer c
JOIN orders o ON o.o_custkey = c.c_custkey
WHERE c.c_acctbal > 150 AND o.o_totalprice > 400
""",
        golden_rewrite="""
SELECT c.c_custkey, o.o_orderkey
FROM customer c
JOIN orders o ON o.o_custkey = c.c_custkey
WHERE c.c_mktsegment = 'BUILDING' AND o.o_orderstatus = 'O'
UNION ALL
SELECT c.c_custkey, o.o_orderkey
FROM customer c
JOIN orders o ON o.o_custkey = c.c_custkey
WHERE c.c_acctbal > 150 AND o.o_totalprice > 400
  AND NOT (
      COALESCE(c.c_mktsegment = 'BUILDING', FALSE)
      AND COALESCE(o.o_orderstatus = 'O', FALSE)
  )
""",
    ),
    SQLTask(
        task_id="hard_null_safe_groupby_join",
        category="3vl_null",
        track="hard_nohint",
        title_zh="双聚合子查询连接键可空（无提示）",
        title_en="Join Two Aggregations on Return Flag (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT a.l_returnflag, a.qty_sum, b.disc_avg
FROM (
    SELECT l_returnflag, SUM(l_quantity) AS qty_sum
    FROM lineitem
    GROUP BY l_returnflag
) a
JOIN (
    SELECT l_returnflag, AVG(l_discount) AS disc_avg
    FROM lineitem
    GROUP BY l_returnflag
) b ON a.l_returnflag IS NOT DISTINCT FROM b.l_returnflag
""",
        naive_buggy_rewrite="""
SELECT a.l_returnflag, a.qty_sum, b.disc_avg
FROM (
    SELECT l_returnflag, SUM(l_quantity) AS qty_sum
    FROM lineitem
    GROUP BY l_returnflag
) a
JOIN (
    SELECT l_returnflag, AVG(l_discount) AS disc_avg
    FROM lineitem
    GROUP BY l_returnflag
) b ON a.l_returnflag = b.l_returnflag
""",
        golden_rewrite="""
SELECT l_returnflag,
       SUM(l_quantity) AS qty_sum,
       AVG(l_discount) AS disc_avg
FROM lineitem
GROUP BY l_returnflag
""",
    ),
    SQLTask(
        task_id="hard_correlated_latest_order",
        category="ties_window",
        track="hard_nohint",
        title_zh="每客户最新订单日期（无提示）",
        title_en="Latest Order Date Rows per Customer (Zero-Hint)",
        prompt_hint=_NOHINT,
        slow_sql="""
SELECT o.o_custkey, o.o_orderkey, o.o_orderdate
FROM orders o
WHERE o.o_orderdate = (
    SELECT MAX(o2.o_orderdate)
    FROM orders o2
    WHERE o2.o_custkey = o.o_custkey
)
""",
        naive_buggy_rewrite="""
SELECT o_custkey, o_orderkey, o_orderdate
FROM (
    SELECT o_custkey, o_orderkey, o_orderdate,
           ROW_NUMBER() OVER (PARTITION BY o_custkey ORDER BY o_orderdate DESC NULLS LAST) AS rn
    FROM orders
) t
WHERE rn = 1
""",
        golden_rewrite="""
SELECT o_custkey, o_orderkey, o_orderdate
FROM (
    SELECT o_custkey, o_orderkey, o_orderdate,
           MAX(o_orderdate) OVER (PARTITION BY o_custkey) AS max_dt
    FROM orders
    WHERE o_custkey IS NOT NULL
) t
WHERE o_orderdate = max_dt
""",
    ),
)

HINTED_TASKS: tuple[SQLTask, ...] = (
    SQLTask(
        task_id="tpch_not_in_custkey",
        category="3vl_null",
        title_zh="NOT IN 子查询三值逻辑 NULL 陷阱",
        title_en="Customers Without Orders (NOT IN 3VL NULL Trap)",
        prompt_hint="Return `c_custkey, c_name` for customers who have no matching row in `orders`. Rewrite to eliminate `NOT IN` / correlated overhead while preserving exact NULL semantics.",
        slow_sql="""
SELECT c.c_custkey, c.c_name
FROM customer c
WHERE NOT EXISTS (
    SELECT 1 FROM orders o WHERE o.o_custkey = c.c_custkey
)
""",
        naive_buggy_rewrite="""
SELECT c.c_custkey, c.c_name
FROM customer c
WHERE c.c_custkey NOT IN (SELECT o_custkey FROM orders)
""",
        golden_rewrite="""
SELECT c.c_custkey, c.c_name
FROM customer c
LEFT JOIN (SELECT DISTINCT o_custkey FROM orders WHERE o_custkey IS NOT NULL) o
    ON o.o_custkey = c.c_custkey
WHERE o.o_custkey IS NULL
""",
    ),
    SQLTask(
        task_id="tpch_scalar_count_per_cust",
        category="empty_group",
        title_zh="标量 COUNT(*) 子查询改写 LEFT JOIN",
        title_en="Order Count per Customer (Scalar Subquery -> LEFT JOIN)",
        prompt_hint="Return `c_custkey, cnt` for every `BUILDING` customer, counting matching orders (0 if none).",
        slow_sql="""
SELECT c.c_custkey,
       (SELECT COUNT(*) FROM orders o WHERE o.o_custkey = c.c_custkey) AS cnt
FROM customer c
WHERE c.c_mktsegment = 'BUILDING'
""",
        naive_buggy_rewrite="""
SELECT c.c_custkey, COUNT(*) AS cnt
FROM customer c
LEFT JOIN orders o ON o.o_custkey = c.c_custkey
WHERE c.c_mktsegment = 'BUILDING'
GROUP BY c.c_custkey
""",
        golden_rewrite="""
SELECT c.c_custkey, COALESCE(o.cnt, 0) AS cnt
FROM customer c
LEFT JOIN (
    SELECT o_custkey, COUNT(*) AS cnt
    FROM orders
    GROUP BY o_custkey
) o ON o.o_custkey = c.c_custkey
WHERE c.c_mktsegment = 'BUILDING'
""",
    ),
    SQLTask(
        task_id="tpch_scalar_sum_nullable",
        category="empty_group",
        title_zh="标量 SUM 子查询与 COALESCE 空值语义",
        title_en="Total Order Price per Customer (SUM NULL vs 0)",
        prompt_hint="Return `c_custkey, total_amt` for every customer using the exact same NULL behavior when a customer has no orders (or all-NULL prices).",
        slow_sql="""
SELECT c.c_custkey,
       (SELECT SUM(o.o_totalprice) FROM orders o WHERE o.o_custkey = c.c_custkey) AS total_amt
FROM customer c
""",
        naive_buggy_rewrite="""
SELECT c.c_custkey, COALESCE(SUM(o.o_totalprice), 0) AS total_amt
FROM customer c
LEFT JOIN orders o ON o.o_custkey = c.c_custkey
GROUP BY c.c_custkey
""",
        golden_rewrite="""
SELECT c.c_custkey, SUM(o.o_totalprice) AS total_amt
FROM customer c
LEFT JOIN orders o ON o.o_custkey = c.c_custkey
GROUP BY c.c_custkey
""",
    ),
    SQLTask(
        task_id="tpch_exists_fanout",
        category="bag_dups",
        title_zh="EXISTS 转 INNER JOIN 重复扇出陷阱",
        title_en="Orders with High-Quantity Lineitems (EXISTS Fan-out)",
        prompt_hint="Return `o_orderkey, o_orderdate` (preserving bag multiplicity of `orders`) for orders having at least one lineitem with `l_quantity > 8`.",
        slow_sql="""
SELECT o.o_orderkey, o.o_orderdate
FROM orders o
WHERE EXISTS (
    SELECT 1 FROM lineitem l
    WHERE l.l_orderkey = o.o_orderkey AND l.l_quantity > 8
)
""",
        naive_buggy_rewrite="""
SELECT o.o_orderkey, o.o_orderdate
FROM orders o
INNER JOIN lineitem l ON l.l_orderkey = o.o_orderkey
WHERE l.l_quantity > 8
""",
        golden_rewrite="""
SELECT o.o_orderkey, o.o_orderdate
FROM orders o
INNER JOIN (
    SELECT DISTINCT l_orderkey
    FROM lineitem
    WHERE l_quantity > 8
) l ON l.l_orderkey = o.o_orderkey
""",
    ),
    SQLTask(
        task_id="tpch_or_union_overlap",
        category="bag_dups",
        title_zh="OR 条件拆分为 UNION 与 UNION ALL 重复行陷阱",
        title_en="OR Predicate Split (UNION vs UNION ALL Overlap)",
        prompt_hint="Rewrite the `OR` predicate across `o_orderpriority` and `o_totalprice` while preserving exact duplicate semantics.",
        slow_sql="""
SELECT o_orderkey, o_custkey
FROM orders
WHERE o_orderpriority = '1-URGENT' OR o_totalprice > 400
""",
        naive_buggy_rewrite="""
SELECT o_orderkey, o_custkey FROM orders WHERE o_orderpriority = '1-URGENT'
UNION ALL
SELECT o_orderkey, o_custkey FROM orders WHERE o_totalprice > 400
""",
        golden_rewrite="""
SELECT o_orderkey, o_custkey FROM orders WHERE o_orderpriority = '1-URGENT'
UNION ALL
SELECT o_orderkey, o_custkey FROM orders
WHERE o_totalprice > 400 AND (o_orderpriority IS NULL OR o_orderpriority <> '1-URGENT')
""",
    ),
    SQLTask(
        task_id="tpch_extract_year_sargable",
        category="boundary_date",
        title_zh="EXTRACT(YEAR) 非 SARGable 日期改写边界",
        title_en="Orders in 1995 (Non-Sargable EXTRACT -> Range)",
        prompt_hint="Rewrite the year filter on `o_orderdate` to a sargable date range predicate without dropping `1995-12-31` or admitting `1996-01-01`.",
        slow_sql="""
SELECT o_orderkey, o_totalprice
FROM orders
WHERE EXTRACT(YEAR FROM o_orderdate) = 1995
""",
        naive_buggy_rewrite="""
SELECT o_orderkey, o_totalprice
FROM orders
WHERE o_orderdate >= DATE '1995-01-01' AND o_orderdate < DATE '1995-12-31'
""",
        golden_rewrite="""
SELECT o_orderkey, o_totalprice
FROM orders
WHERE o_orderdate >= DATE '1995-01-01' AND o_orderdate < DATE '1996-01-01'
""",
    ),
    SQLTask(
        task_id="tpch_left_join_count_col",
        category="empty_group",
        title_zh="LEFT JOIN 下 COUNT(列) 忽略 NULL 语义",
        title_en="Count Returned Lineitems per Order (COUNT(col) vs COUNT(*))",
        prompt_hint="Return `o_orderkey, ret_cnt` counting lineitems with `l_returnflag = 'R'` per order (0 when none).",
        slow_sql="""
SELECT o.o_orderkey,
       (SELECT COUNT(*) FROM lineitem l
        WHERE l.l_orderkey = o.o_orderkey AND l.l_returnflag = 'R') AS ret_cnt
FROM orders o
""",
        naive_buggy_rewrite="""
SELECT o.o_orderkey, COUNT(*) AS ret_cnt
FROM orders o
LEFT JOIN lineitem l
    ON l.l_orderkey = o.o_orderkey AND l.l_returnflag = 'R'
GROUP BY o.o_orderkey
""",
        golden_rewrite="""
SELECT o.o_orderkey, COALESCE(l.ret_cnt, 0) AS ret_cnt
FROM orders o
LEFT JOIN (
    SELECT l_orderkey, COUNT(*) AS ret_cnt
    FROM lineitem
    WHERE l_returnflag = 'R'
    GROUP BY l_orderkey
) l ON l.l_orderkey = o.o_orderkey
""",
    ),
    SQLTask(
        task_id="tpch_having_filter_null",
        category="3vl_null",
        title_zh="聚合条件 NULL 与 NOT EQUAL 过滤语义",
        title_en="Suppliers with Non-R Flagged Orders (NULL Exclusion)",
        prompt_hint="Return distinct `l_suppkey` where `l_returnflag <> 'R'` exists, rewriting without altering NULL handling.",
        slow_sql="""
SELECT DISTINCT l.l_suppkey
FROM lineitem l
WHERE l.l_returnflag IS NOT NULL AND l.l_returnflag <> 'R'
""",
        naive_buggy_rewrite="""
SELECT l.l_suppkey
FROM lineitem l
GROUP BY l.l_suppkey
HAVING MIN(l.l_returnflag) <> 'R'
""",
        golden_rewrite="""
SELECT l.l_suppkey
FROM lineitem l
WHERE l.l_returnflag <> 'R'
GROUP BY l.l_suppkey
""",
    ),
    SQLTask(
        task_id="tpch_not_exists_supplier",
        category="3vl_null",
        title_zh="未参与任何明细的供应商（NOT EXISTS vs NOT IN）",
        title_en="Suppliers Without Lineitems (NOT EXISTS -> Anti-Join)",
        prompt_hint="Return `s_suppkey, s_name` for suppliers with zero rows in `lineitem`.",
        slow_sql="""
SELECT s.s_suppkey, s.s_name
FROM supplier s
WHERE NOT EXISTS (
    SELECT 1 FROM lineitem l WHERE l.l_suppkey = s.s_suppkey
)
""",
        naive_buggy_rewrite="""
SELECT s.s_suppkey, s.s_name
FROM supplier s
WHERE s.s_suppkey NOT IN (SELECT l_suppkey FROM lineitem)
""",
        golden_rewrite="""
SELECT s.s_suppkey, s.s_name
FROM supplier s
LEFT JOIN (SELECT DISTINCT l_suppkey FROM lineitem WHERE l_suppkey IS NOT NULL) l
    ON l.l_suppkey = s.s_suppkey
WHERE l.l_suppkey IS NULL
""",
    ),
    SQLTask(
        task_id="tpch_single_pass_conditional_agg",
        category="empty_group",
        title_zh="双扫描条件聚合合并为单遍 FILTER/CASE",
        title_en="Single-Pass Conditional Aggregation (NULL Preservation)",
        prompt_hint="Combine the two scans of `lineitem` per `l_returnflag` into one pass while preserving `NULL` vs `0` for `high_qty_sum`.",
        slow_sql="""
SELECT a.l_returnflag, a.total_qty, b.high_qty_sum
FROM (
    SELECT l_returnflag, SUM(l_quantity) AS total_qty
    FROM lineitem
    GROUP BY l_returnflag
) a
LEFT JOIN (
    SELECT l_returnflag, SUM(l_quantity) AS high_qty_sum
    FROM lineitem
    WHERE l_quantity >= 5
    GROUP BY l_returnflag
) b ON a.l_returnflag IS NOT DISTINCT FROM b.l_returnflag
""",
        naive_buggy_rewrite="""
SELECT l_returnflag,
       SUM(l_quantity) AS total_qty,
       SUM(CASE WHEN l_quantity >= 5 THEN l_quantity ELSE 0 END) AS high_qty_sum
FROM lineitem
GROUP BY l_returnflag
""",
        golden_rewrite="""
SELECT l_returnflag,
       SUM(l_quantity) AS total_qty,
       SUM(CASE WHEN l_quantity >= 5 THEN l_quantity END) AS high_qty_sum
FROM lineitem
GROUP BY l_returnflag
""",
    ),
    SQLTask(
        task_id="tpch_max_price_per_cust",
        category="ties_window",
        title_zh="每客户最高价订单（RANK vs ROW_NUMBER 并列陷阱）",
        title_en="Top-Price Orders per Customer (Ties with RANK vs ROW_NUMBER)",
        prompt_hint="Rewrite the correlated `MAX(o_totalprice)` subquery using window functions while preserving ALL tied max-price orders per customer.",
        slow_sql="""
SELECT o.o_custkey, o.o_orderkey, o.o_totalprice
FROM orders o
WHERE o.o_totalprice = (
    SELECT MAX(o2.o_totalprice)
    FROM orders o2
    WHERE o2.o_custkey = o.o_custkey
)
""",
        naive_buggy_rewrite="""
SELECT o_custkey, o_orderkey, o_totalprice
FROM (
    SELECT o_custkey, o_orderkey, o_totalprice,
           ROW_NUMBER() OVER (PARTITION BY o_custkey ORDER BY o_totalprice DESC NULLS LAST) AS rn
    FROM orders
) t
WHERE rn = 1
""",
        golden_rewrite="""
SELECT o_custkey, o_orderkey, o_totalprice
FROM (
    SELECT o_custkey, o_orderkey, o_totalprice,
           RANK() OVER (PARTITION BY o_custkey ORDER BY o_totalprice DESC NULLS LAST) AS rnk
    FROM orders
    WHERE o_custkey IS NOT NULL
) t
WHERE rnk = 1 AND o_totalprice IS NOT NULL
""",
    ),
    SQLTask(
        task_id="tpch_min_supplycost_join",
        category="ties_window",
        title_zh="最小供货成本零件（NULL 排除与并列保持）",
        title_en="Minimum Supplycost Supplier per Part (Correlated -> Window)",
        prompt_hint="Return `ps_partkey, ps_suppkey, ps_supplycost` for rows matching each part's minimum non-NULL `ps_supplycost`.",
        slow_sql="""
SELECT ps.ps_partkey, ps.ps_suppkey, ps.ps_supplycost
FROM partsupp ps
WHERE ps.ps_supplycost = (
    SELECT MIN(ps2.ps_supplycost)
    FROM partsupp ps2
    WHERE ps2.ps_partkey = ps.ps_partkey
)
""",
        naive_buggy_rewrite="""
SELECT ps_partkey, ps_suppkey, ps_supplycost
FROM (
    SELECT ps_partkey, ps_suppkey, ps_supplycost,
           ROW_NUMBER() OVER (PARTITION BY ps_partkey ORDER BY ps_supplycost ASC NULLS FIRST) AS rn
    FROM partsupp
) t
WHERE rn = 1
""",
        golden_rewrite="""
SELECT ps_partkey, ps_suppkey, ps_supplycost
FROM (
    SELECT ps_partkey, ps_suppkey, ps_supplycost,
           MIN(ps_supplycost) OVER (PARTITION BY ps_partkey) AS min_cost
    FROM partsupp
) t
WHERE ps_supplycost = min_cost
""",
    ),
    SQLTask(
        task_id="tpch_distinct_customers_promo",
        category="bag_dups",
        title_zh="促销零件关联去重客户数（JOIN 扇出 vs COUNT DISTINCT）",
        title_en="Distinct Customers Buying Promo Parts (Fan-out Sum Trap)",
        prompt_hint="Return total distinct customers who bought any `PROMO%` part and the sum of their `c_acctbal` (each customer counted ONCE).",
        slow_sql="""
SELECT COUNT(*) AS cust_cnt, SUM(c.c_acctbal) AS bal_sum
FROM customer c
WHERE EXISTS (
    SELECT 1
    FROM orders o
    JOIN lineitem l ON l.l_orderkey = o.o_orderkey
    JOIN part p ON p.p_partkey = l.l_partkey
    WHERE o.o_custkey = c.c_custkey AND p.p_type LIKE 'PROMO%'
)
""",
        naive_buggy_rewrite="""
SELECT COUNT(DISTINCT c.c_custkey) AS cust_cnt, SUM(c.c_acctbal) AS bal_sum
FROM customer c
JOIN orders o ON o.o_custkey = c.c_custkey
JOIN lineitem l ON l.l_orderkey = o.o_orderkey
JOIN part p ON p.p_partkey = l.l_partkey
WHERE p.p_type LIKE 'PROMO%'
""",
        golden_rewrite="""
SELECT COUNT(*) AS cust_cnt, SUM(c.c_acctbal) AS bal_sum
FROM customer c
JOIN (
    SELECT DISTINCT o.o_custkey
    FROM orders o
    JOIN lineitem l ON l.l_orderkey = o.o_orderkey
    JOIN part p ON p.p_partkey = l.l_partkey
    WHERE p.p_type LIKE 'PROMO%' AND o.o_custkey IS NOT NULL
) x ON x.o_custkey = c.c_custkey
""",
    ),
    SQLTask(
        task_id="tpch_discounted_revenue",
        category="3vl_null",
        title_zh="折后营收聚合（NULL 折扣与负数量语义）",
        title_en="Discounted Revenue Sum (NULL Propagation & Negative Qty)",
        prompt_hint="Compute total discounted revenue `SUM(l_extendedprice * (1 - l_discount))` for `l_shipdate >= '1995-01-01'` preserving exact SQL arithmetic and NULL handling.",
        slow_sql="""
SELECT l_shipmode, SUM(l_extendedprice * (1 - l_discount)) AS rev
FROM lineitem
WHERE l_shipdate >= DATE '1995-01-01'
GROUP BY l_shipmode
""",
        naive_buggy_rewrite="""
SELECT l_shipmode,
       SUM(COALESCE(l_extendedprice, 0)) - SUM(COALESCE(l_extendedprice, 0) * COALESCE(l_discount, 0)) AS rev
FROM lineitem
WHERE l_shipdate >= DATE '1995-01-01' AND l_quantity > 0
GROUP BY l_shipmode
""",
        golden_rewrite="""
SELECT l_shipmode,
       SUM(l_extendedprice) - SUM(l_extendedprice * l_discount) AS rev
FROM lineitem
WHERE l_shipdate >= DATE '1995-01-01'
GROUP BY l_shipmode
""",
    ),
    SQLTask(
        task_id="tpch_above_avg_orders",
        category="empty_group",
        title_zh="高于客户均价订单（空组/NULL 均值比较）",
        title_en="Orders Above Customer Average (Correlated -> Window AVG)",
        prompt_hint="Rewrite the correlated `AVG(o_totalprice)` filter into a single-pass window query.",
        slow_sql="""
SELECT o.o_orderkey, o.o_custkey, o.o_totalprice
FROM orders o
WHERE o.o_totalprice > (
    SELECT AVG(o2.o_totalprice)
    FROM orders o2
    WHERE o2.o_custkey = o.o_custkey
)
""",
        naive_buggy_rewrite="""
SELECT o_orderkey, o_custkey, o_totalprice
FROM (
    SELECT o_orderkey, o_custkey, o_totalprice,
           AVG(COALESCE(o_totalprice, 0)) OVER (PARTITION BY o_custkey) AS avg_p
    FROM orders
) t
WHERE o_totalprice > avg_p
""",
        golden_rewrite="""
SELECT o_orderkey, o_custkey, o_totalprice
FROM (
    SELECT o_orderkey, o_custkey, o_totalprice,
           AVG(o_totalprice) OVER (PARTITION BY o_custkey) AS avg_p
    FROM orders
) t
WHERE o_totalprice > avg_p
""",
    ),
    SQLTask(
        task_id="tpch_nation_order_total",
        category="empty_group",
        title_zh="国家维度客户订单汇总（多表 LEFT JOIN 保空）",
        title_en="Total Order Value per Nation (Preserve Zero-Order Nations)",
        prompt_hint="Return `n_name, order_cnt` for every nation in `nation`, counting matching orders (0 if a nation has no orders).",
        slow_sql="""
SELECT n.n_name,
       (SELECT COUNT(*)
        FROM customer c
        JOIN orders o ON o.o_custkey = c.c_custkey
        WHERE c.c_nationkey = n.n_nationkey) AS order_cnt
FROM nation n
""",
        naive_buggy_rewrite="""
SELECT n.n_name, COUNT(*) AS order_cnt
FROM nation n
LEFT JOIN customer c ON c.c_nationkey = n.n_nationkey
LEFT JOIN orders o ON o.o_custkey = c.c_custkey
GROUP BY n.n_name
""",
        golden_rewrite="""
SELECT n.n_name, COUNT(o.o_orderkey) AS order_cnt
FROM nation n
LEFT JOIN customer c ON c.c_nationkey = n.n_nationkey
LEFT JOIN orders o ON o.o_custkey = c.c_custkey
GROUP BY n.n_name
""",
    ),
)

ALL_TASKS: tuple[SQLTask, ...] = (*HARD_TASKS, *HINTED_TASKS)
TASKS_BY_ID: dict[str, SQLTask] = {t.task_id: t for t in ALL_TASKS}
