"""Step 7 - Load the GOLD layer into PostgreSQL (schema `gold`), the serving layer for the dashboard export.

lake/gold/*  +  lake/_meta/quality_gates  ->  PostgreSQL  gold.*

- Uses PostgreSQL COPY (fast: millions of rows in a few minutes).
- One transaction: if any table fails or a row count does not reconcile,
  everything rolls back and the dashboard export keeps reading the previous good load.
- Your 2012 tables in the `public` schema are not touched.

Run:  python 7_load_gold_postgres.py
"""
import argparse
import io
import os
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from db import get_engine
from pipeline.logs import get_logger

log = get_logger("load_gold")

TABLES = {  # table -> index columns
    "dim_district": ["district_key"],
    "dim_year": ["year"],
    "dim_age": ["age"],
    "fact_child": ["year", "district_key", "household_key"],
    "fact_household": ["year", "district_key"],
    "kpi_district_year": ["year", "district_key"],
    "kpi_factor_year": ["year", "factor"],
    "kpi_learning_year": ["year"],
    "kpi_district_priority": ["district_key"],
    "events_district_day": ["district_key"],      # live feed (step 10), optional
    "events_rejections": ["reject_reason"],
    "kpi_school_supply": ["year", "district_key"],
    "dq_rejections": ["year"],
}


def read_parquet_dir(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path, dtype_backend="numpy_nullable")
    if "year" in df.columns:  # partition column comes back as a category
        df["year"] = df["year"].astype("int64")
    return df


def copy_into(conn, df: pd.DataFrame, table: str) -> None:
    df.head(0).to_sql(table, conn, schema="gold", if_exists="replace", index=False)
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="")
    buf.seek(0)
    cols = ", ".join(f'"{c}"' for c in df.columns)
    cur = conn.connection.cursor()  # same DB connection -> same transaction
    cur.copy_expert(f'COPY gold."{table}" ({cols}) FROM STDIN WITH (FORMAT csv, NULL \'\')', buf)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lake", default=os.getenv("LAKE_DIR", "lake"))
    args = ap.parse_args()
    lake = Path(args.lake)

    frames = {}
    for t in TABLES:
        p = lake / "gold" / t
        if p.exists():
            frames[t] = read_parquet_dir(p)
        else:
            log.warning("skip %s (not built - e.g. no school files)", t)
    if "fact_child" not in frames:
        sys.exit("gold/fact_child not found. Run spark/6_silver_gold.py first.")
    gates = lake / "_meta" / "quality_gates"
    if gates.exists():
        frames["quality_gates"] = read_parquet_dir(gates)
    TABLES["quality_gates"] = ["run_id"]
    batches = lake / "_meta" / "stream_batches"
    if batches.exists():                       # live feed reconciliation (step 10)
        frames["stream_batches"] = read_parquet_dir(batches)
        TABLES["stream_batches"] = ["batch_id"]

    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS gold"))
        for t, df in frames.items():
            copy_into(conn, df, t)
            for col in TABLES[t]:
                conn.execute(text(f'CREATE INDEX ON gold."{t}" ("{col}")'))
            n_db = conn.execute(text(f'SELECT COUNT(*) FROM gold."{t}"')).scalar()
            ok = n_db == len(df)
            log.info("  [%s] gold.%-20s parquet %10s | db %10s", "OK" if ok else "MISMATCH", t,
                     f"{len(df):,}", f"{n_db:,}")
            if not ok:
                raise RuntimeError(f"Row count mismatch in {t} - rolled back")
    log.info("Gold loaded into PostgreSQL schema 'gold'. Next: python 11_export_dashboard_data.py")


if __name__ == "__main__":
    main()
