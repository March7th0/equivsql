"""12 deterministic adversarial mini-databases on the exact TPC-H schema.

Injects NULLs in join/`NOT IN`/`GROUP BY`/aggregate columns, duplicate fan-out keys,
empty groups, zero/negative quantities & discounts, boundary dates, and tied sort keys.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import duckdb

__all__ = [
    "ADVERSARIAL_DBS",
    "MiniDB",
    "load_minidb",
]

# Exact TPC-H schema WITHOUT NOT NULL constraints so 3VL NULL traps are faithfully exercised!
_SCHEMA_DDL = """
CREATE TABLE region (
    r_regionkey INTEGER,
    r_name VARCHAR,
    r_comment VARCHAR
);
CREATE TABLE nation (
    n_nationkey INTEGER,
    n_name VARCHAR,
    n_regionkey INTEGER,
    n_comment VARCHAR
);
CREATE TABLE supplier (
    s_suppkey INTEGER,
    s_name VARCHAR,
    s_address VARCHAR,
    s_nationkey INTEGER,
    s_phone VARCHAR,
    s_acctbal DECIMAL(15,2),
    s_comment VARCHAR
);
CREATE TABLE customer (
    c_custkey INTEGER,
    c_name VARCHAR,
    c_address VARCHAR,
    c_nationkey INTEGER,
    c_phone VARCHAR,
    c_acctbal DECIMAL(15,2),
    c_mktsegment VARCHAR,
    c_comment VARCHAR
);
CREATE TABLE part (
    p_partkey INTEGER,
    p_name VARCHAR,
    p_mfgr VARCHAR,
    p_brand VARCHAR,
    p_type VARCHAR,
    p_size INTEGER,
    p_container VARCHAR,
    p_retailprice DECIMAL(15,2),
    p_comment VARCHAR
);
CREATE TABLE partsupp (
    ps_partkey INTEGER,
    ps_suppkey INTEGER,
    ps_availqty INTEGER,
    ps_supplycost DECIMAL(15,2),
    ps_comment VARCHAR
);
CREATE TABLE orders (
    o_orderkey INTEGER,
    o_custkey INTEGER,
    o_orderstatus VARCHAR,
    o_totalprice DECIMAL(15,2),
    o_orderdate DATE,
    o_orderpriority VARCHAR,
    o_clerk VARCHAR,
    o_shippriority INTEGER,
    o_comment VARCHAR
);
CREATE TABLE lineitem (
    l_orderkey INTEGER,
    l_partkey INTEGER,
    l_suppkey INTEGER,
    l_linenumber INTEGER,
    l_quantity DECIMAL(15,2),
    l_extendedprice DECIMAL(15,2),
    l_discount DECIMAL(15,2),
    l_tax DECIMAL(15,2),
    l_returnflag VARCHAR,
    l_linestatus VARCHAR,
    l_shipdate DATE,
    l_commitdate DATE,
    l_receiptdate DATE,
    l_shipinstruct VARCHAR,
    l_shipmode VARCHAR,
    l_comment VARCHAR
);
"""


@dataclass(frozen=True)
class MiniDB:
    name: str
    description: str
    tables: dict[str, list[tuple[Any, ...]]]


def _base_tables() -> dict[str, list[tuple[Any, ...]]]:
    return {
        "region": [
            (0, "AFRICA", "r0"),
            (1, "AMERICA", "r1"),
            (2, "ASIA", "r2"),
        ],
        "nation": [
            (1, "ARGENTINA", 1, "n1"),
            (2, "BRAZIL", 1, "n2"),
            (3, "CHINA", 2, "n3"),
        ],
        "supplier": [
            (1, "S1", "addr1", 1, "111", 100.0, "s1"),
            (2, "S2", "addr2", 2, "222", 200.0, "s2"),
            (3, "S3", "addr3", 3, "333", 0.0, "s3"),
        ],
        "customer": [
            (1, "C1", "a1", 1, "1", 100.0, "BUILDING", "c1"),
            (2, "C2", "a2", 2, "2", 200.0, "AUTOMOBILE", "c2"),
            (3, "C3", "a3", 3, "3", -50.0, "BUILDING", "c3"),
            (4, "C4", "a4", 1, "4", 0.0, "MACHINERY", "c4"),
        ],
        "part": [
            (1, "P1", "M1", "Brand#11", "PROMO BRASS", 10, "SM BOX", 100.0, "p1"),
            (2, "P2", "M2", "Brand#12", "STANDARD STEEL", 20, "LG PKG", 200.0, "p2"),
            (3, "P3", "M3", "Brand#13", "PROMO COPPER", 15, "SM BOX", 50.0, "p3"),
        ],
        "partsupp": [
            (1, 1, 10, 50.0, "ps1"),
            (2, 2, 20, 80.0, "ps2"),
        ],
        "orders": [
            (10, 1, "O", 500.0, "1995-03-15", "1-URGENT", "Clerk#1", 0, "o10"),
            (20, 2, "F", 300.0, "1995-06-01", "2-HIGH", "Clerk#2", 1, "o20"),
            (30, 3, "P", 700.0, "1996-01-01", "3-MEDIUM", "Clerk#3", 0, "o30"),
        ],
        "lineitem": [
            (10, 1, 1, 1, 10.0, 1000.0, 0.05, 0.02, "R", "F", "1995-04-01", "1995-03-20", "1995-04-10", "DELIVER IN PERSON", "MAIL", "l1"),
            (10, 2, 2, 2, 5.0, 500.0, 0.00, 0.04, "A", "F", "1995-04-05", "1995-03-25", "1995-04-12", "NONE", "AIR", "l2"),
            (20, 1, 1, 1, 2.0, 200.0, 0.10, 0.00, "N", "O", "1995-07-01", "1995-06-15", "1995-07-05", "DELIVER IN PERSON", "SHIP", "l3"),
        ],
    }


def _build_all() -> tuple[MiniDB, ...]:
    # 1. NULL in o_custkey (breaks NOT IN vs NOT EXISTS 3VL!)
    t1 = _base_tables()
    t1["orders"].append((40, None, "O", 100.0, "1995-05-01", "1-URGENT", "Clerk#4", 0, "null_fk"))
    t1["orders"].append((50, 1, "F", 200.0, "1995-05-02", "2-HIGH", "Clerk#5", 0, "dup_c1"))

    # 2. NULL in lineitem prices/quantities/discounts/returnflag/orderkey/suppkey + 'Z' > 'R'
    t2 = _base_tables()
    t2["lineitem"].extend([
        (10, 1, 1, 3, None, None, None, 0.02, None, "F", "1995-04-10", "1995-03-20", "1995-04-15", "NONE", "MAIL", "nulls"),
        (None, 2, None, 1, 3.0, 300.0, 0.05, 0.01, "R", "O", "1995-08-01", "1995-07-15", "1995-08-10", "NONE", "AIR", "null_ok"),
        (10, 1, 1, 4, 1.0, 100.0, 0.01, 0.01, "Z", "F", "1995-04-11", "1995-03-20", "1995-04-16", "NONE", "MAIL", "gt_R"),
    ])
    t2["supplier"].append((4, "S4", "addr4", 1, "444", 50.0, "orphan_s4"))
    t2["lineitem"] = [r for r in t2["lineitem"] if not (r[0] == 10 and r[2] == 2)]
    t2["lineitem"].append((10, 2, 1, 2, 5.0, 500.0, 0.0, 0.04, "R", "F", "1995-04-05", "1995-03-25", "1995-04-12", "NONE", "AIR", "s1_R"))
    # Give supplier 2 both 'R' and 'Z' (MIN='R', so HAVING MIN <> 'R' wrongly drops supplier 2!)
    t2["lineitem"].append((20, 2, 2, 2, 1.0, 50.0, 0.0, 0.01, "R", "F", "1995-07-02", "1995-06-15", "1995-07-06", "NONE", "AIR", "s2_R"))
    t2["lineitem"].append((20, 2, 2, 3, 1.0, 50.0, 0.0, 0.01, "Z", "F", "1995-07-02", "1995-06-15", "1995-07-06", "NONE", "AIR", "s2_Z"))
    # Add NULL l_partkey with l_returnflag='R' for NOT IN 3VL collapse on parts
    t2["lineitem"].append((20, None, 1, 4, 1.0, 50.0, 0.0, 0.01, "R", "F", "1995-07-02", "1995-06-15", "1995-07-06", "NONE", "AIR", "null_pk"))

    # 3. Duplicate fan-out rows in orders & lineitem (breaks EXISTS->JOIN, UNION->UNION ALL!)
    t3 = _base_tables()
    t3["orders"].extend([
        (10, 1, "O", 500.0, "1995-03-15", "1-URGENT", "Clerk#1", 0, "dup_o10"),
        (20, 2, "F", 300.0, "1995-06-01", "2-HIGH", "Clerk#2", 1, "dup_o20"),
    ])
    t3["lineitem"].extend([
        (10, 1, 1, 1, 10.0, 1000.0, 0.05, 0.02, "R", "F", "1995-04-01", "1995-03-20", "1995-04-10", "DELIVER IN PERSON", "MAIL", "dup_l1"),
        (20, 2, 1, 2, 4.0, 400.0, 0.02, 0.01, "R", "F", "1995-07-02", "1995-06-16", "1995-07-06", "NONE", "AIR", "extra_l20"),
        (20, 3, 2, 3, 6.0, 600.0, 0.05, 0.02, "A", "F", "1995-07-03", "1995-06-17", "1995-07-07", "NONE", "SHIP", "extra_l20b"),
    ])

    # 4. Empty lineitem & orders (tests COUNT=0 vs SUM=NULL & empty result sets)
    t4 = _base_tables()
    t4["orders"] = []
    t4["lineitem"] = []

    # 5. Customers with zero orders + NULL c_acctbal + NULL c_mktsegment
    t5 = _base_tables()
    t5["customer"].extend([
        (5, "C5", "a5", None, "5", None, None, "orphan_null"),
        (6, "C6", "a6", 2, "6", 0.0, "BUILDING", "zero_orders"),
    ])

    # 6. Boundary dates (year/month edges + NULL dates)
    t6 = _base_tables()
    t6["orders"].extend([
        (60, 1, "O", 10.0, "1994-12-31", "1-URGENT", "Clerk#6", 0, "prev_year"),
        (61, 1, "O", 20.0, "1995-01-01", "1-URGENT", "Clerk#6", 0, "start_95"),
        (62, 1, "O", 30.0, "1995-12-31", "1-URGENT", "Clerk#6", 0, "end_95"),
        (63, 2, "F", 40.0, "1996-01-01", "1-URGENT", "Clerk#6", 0, "next_year"),
        (64, 3, "O", 50.0, None, "1-URGENT", "Clerk#6", 0, "null_date"),
    ])
    t6["lineitem"].extend([
        (60, 1, 1, 1, 1.0, 100.0, 0.05, 0.01, "R", "F", "1994-12-31", "1994-12-20", "1995-01-01", "NONE", "AIR", "edge_94"),
        (61, 1, 1, 1, 1.0, 100.0, 0.05, 0.01, "R", "F", "1995-01-01", "1995-01-01", "1995-01-02", "NONE", "AIR", "edge_95a"),
        (62, 1, 1, 1, 1.0, 100.0, 0.05, 0.01, "R", "F", "1995-12-31", "1995-12-30", "1996-01-01", "NONE", "AIR", "edge_95b"),
    ])

    # 7. Tied prices & orderdates for window RANK / DENSE_RANK / ROW_NUMBER / LAG traps
    t7 = _base_tables()
    t7["orders"].extend([
        (70, 1, "O", 500.0, "1995-03-15", "1-URGENT", "Clerk#7", 0, "tie_price_date"),
        (71, 1, "F", 500.0, "1995-03-15", "2-HIGH", "Clerk#7", 0, "tie_price_date2"),
        (72, 1, "O", None, "1995-03-16", "1-URGENT", "Clerk#7", 0, "null_price"),
        (73, 1, "O", 250.0, "1995-03-17", "1-URGENT", "Clerk#7", 0, "below_tie_dr2_vs_rank4"),
        (74, 2, "O", None, "1995-06-02", "2-HIGH", "Clerk#7", 0, "avg_coalesce_trap_c2"),
    ])

    # 8. Zero & negative quantities/discounts/prices/acctbal
    t8 = _base_tables()
    t8["lineitem"].extend([
        (10, 3, 3, 3, 0.0, 0.0, 0.0, 0.0, "N", "O", "1995-05-01", "1995-05-01", "1995-05-02", "NONE", "RAIL", "zero"),
        (20, 3, 3, 2, -5.0, -500.0, 0.50, 0.10, "R", "F", "1995-05-02", "1995-05-01", "1995-05-03", "NONE", "RAIL", "neg"),
    ])
    t8["customer"].append((7, "C7", "a7", 1, "7", -999.0, "BUILDING", "neg_bal"))

    # 9. Overlap predicate OR -> UNION vs UNION ALL (same row matches BOTH branches!)
    t9 = _base_tables()
    t9["orders"].append((90, 1, "F", 9999.0, "1995-06-15", "1-URGENT", "Clerk#9", 0, "matches_both"))
    t9["lineitem"].append((90, 1, 1, 1, 60.0, 6000.0, 0.08, 0.02, "R", "F", "1995-06-20", "1995-06-10", "1995-06-25", "DELIVER IN PERSON", "AIR", "both"))

    # 10. All-NULL aggregate group
    t10 = _base_tables()
    t10["orders"] = [(100, 1, "O", None, "1995-05-05", "1-URGENT", "Clerk#1", 0, "all_null")]
    t10["lineitem"] = [(100, 1, 1, 1, None, None, None, None, None, None, None, None, None, None, None, "all_null")]

    # 11. Many-to-many partsupp fan-out + NULL ps_supplycost
    t11 = _base_tables()
    t11["partsupp"].extend([
        (1, 2, 5, 45.0, "ps_fan1"),
        (1, 3, 8, None, "ps_null_cost"),
        (2, 1, 15, 70.0, "ps_fan2"),
    ])

    # 12. Combined chaos: NULLs + dupes + ties + orphan FKs
    t12 = _base_tables()
    t12["orders"].extend([
        (120, None, "O", 500.0, "1995-03-15", "1-URGENT", "C", 0, "c_null"),
        (121, 999, "F", None, "1995-12-31", "1-URGENT", "C", 0, "c_orphan"),
        (10, 1, "O", 500.0, "1995-03-15", "1-URGENT", "Clerk#1", 0, "c_dup"),
    ])
    t12["lineitem"].extend([
        (120, 1, 1, 1, None, 100.0, 0.05, 0.01, "R", "F", "1995-04-01", "1995-03-20", "1995-04-10", "NONE", "AIR", "c_l1"),
        (121, 999, 999, 1, 1.0, 0.0, None, 0.0, "A", "O", "1995-12-31", "1995-12-30", "1996-01-01", "NONE", "SHIP", "c_l2"),
    ])

    return (
        MiniDB("null_fk_not_in", "NULL foreign key in orders.o_custkey (3VL NOT IN trap)", t1),
        MiniDB("null_lineitem_metrics", "NULL numeric/flag/orderkey values in lineitem", t2),
        MiniDB("duplicate_fanout", "Duplicate rows in orders and lineitem (bag/fan-out trap)", t3),
        MiniDB("empty_facts", "Empty orders and lineitem tables (COUNT=0 vs SUM=NULL)", t4),
        MiniDB("orphan_customers", "Customers with zero orders and NULL attributes", t5),
        MiniDB("boundary_dates", "Year/month boundary dates (1994-12-31, 1995-01-01, 1995-12-31, NULL)", t6),
        MiniDB("tied_sort_keys", "Tied prices/dates and NULLs for window functions", t7),
        MiniDB("zero_and_negative", "Zero and negative quantities/prices/account balances", t8),
        MiniDB("union_overlap", "Rows matching multiple OR predicates (UNION vs UNION ALL)", t9),
        MiniDB("all_null_group", "All-NULL metric group for SUM/AVG/MIN/MAX/COUNT", t10),
        MiniDB("partsupp_fanout_null", "Many-to-many partsupp rows with NULL supplycost", t11),
        MiniDB("combined_chaos", "Combined NULL FKs, orphans, duplicates, and boundary dates", t12),
    )


ADVERSARIAL_DBS: tuple[MiniDB, ...] = _build_all()


def load_minidb(tables: dict[str, list[tuple[Any, ...]]]) -> duckdb.DuckDBPyConnection:
    """Create an in-memory DuckDB populated with `tables` on the exact TPC-H schema."""

    con = duckdb.connect(":memory:", config={"enable_external_access": False})
    con.execute(_SCHEMA_DDL)
    for tname, rows in tables.items():
        if not rows:
            continue
        placeholders = ", ".join(["?"] * len(rows[0]))
        con.executemany(f"INSERT INTO {tname} VALUES ({placeholders})", rows)
    return con
