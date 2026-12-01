"""Step 5 - Ingest raw files into the BRONZE layer (Parquet, partitioned by year).

data/raw/<year>/*.xlsx  ->  lake/bronze/<table>/year=<year>/part-00000.parquet

- Values are stored as text, exactly as in the source (no cleaning here).
- Column names are only made safe (lower-case, '_'), so Spark can read them.
- Lineage columns are added: _source_file, _row_number, _ingested_at.
- Re-running a year replaces ONLY that year's folder (safe re-run).
- A year that fails the schema plan (see 4_profile_sources.py) is not loaded.
- A manifest (lake/_meta/ingest_manifest.csv) records rows, columns and a file hash.

Run:  python 5_ingest_bronze.py                # every year in data/raw/
      python 5_ingest_bronze.py --years 2015    # one year
"""
import argparse
import hashlib
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from pipeline.logs import get_logger
from pipeline.schema import (SchemaError, discover_years, list_source_files, load_config,
                             match_files, parse_years, plan_year)
from pipeline.sources import read_columns, read_source

log = get_logger("ingest_bronze")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def write_partition(df: pd.DataFrame, lake: Path, table: str, year: int) -> None:
    final = lake / "bronze" / table / f"year={year}"
    tmp = lake / "bronze" / table / f"_tmp_year={year}"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    df.to_parquet(tmp / "part-00000.parquet", index=False)  # needs pyarrow
    shutil.rmtree(final, ignore_errors=True)
    tmp.rename(final)                                       # swap in only after a full write


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*")
    ap.add_argument("--raw-root", default=os.getenv("RAW_ROOT", "data/raw"))
    ap.add_argument("--lake", default=os.getenv("LAKE_DIR", "lake"))
    ap.add_argument("--config", default="config/schema_map.yaml")
    args = ap.parse_args()

    cfg = load_config(args.config)
    lake = Path(args.lake)
    years = parse_years(args.years) or discover_years(args.raw_root)
    if not years:
        sys.exit(f"No year folders in {args.raw_root}/")

    manifest_path = lake / "_meta" / "ingest_manifest.csv"
    manifest = pd.read_csv(manifest_path) if manifest_path.exists() else pd.DataFrame()
    run_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new_rows, failed = [], []

    for year in years:
        log.info("==== %s ====", year)
        try:
            files, unmatched = match_files(list_source_files(Path(args.raw_root) / str(year)), cfg, year)
            plan = plan_year(year, files, unmatched, {t: read_columns(f) for t, f in files.items()}, cfg)
        except SchemaError as e:
            log.error("%s", e)
            failed.append(year)
            continue
        if not plan.ok:
            for e in plan.errors:
                log.error("BLOCKED %s: %s", year, e)
            failed.append(year)
            continue
        for w in plan.warnings:
            log.warning("%s", w)

        # Remove partitions of tables that no longer exist for this year (rerun after a file was removed).
        for t in cfg["tables"]:
            if t not in files:
                shutil.rmtree(lake / "bronze" / t / f"year={year}", ignore_errors=True)

        for table, path in files.items():
            df = read_source(path)
            n_cols = df.shape[1]
            df["_source_file"] = f"{year}/{path.name}"
            df["_row_number"] = range(1, len(df) + 1)
            df["_ingested_at"] = run_at
            write_partition(df, lake, table, year)
            log.info("  %-14s <- %-28s %9s rows, %3d cols", table, path.name, f"{len(df):,}", n_cols)
            new_rows.append({"year": year, "table": table, "file": path.name, "rows": len(df),
                             "columns": n_cols, "sha256_16": sha256(path), "ingested_at": run_at})

    if new_rows:
        done_years = {r["year"] for r in new_rows}
        if not manifest.empty:
            manifest = manifest[~manifest["year"].isin(done_years)]
        manifest = pd.concat([manifest, pd.DataFrame(new_rows)], ignore_index=True)
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest.sort_values(["year", "table"]).to_csv(manifest_path, index=False)
        log.info("Manifest updated: %s", manifest_path)

    if failed:
        sys.exit(f"Not ingested: {failed}. Run 4_profile_sources.py for details.")
    log.info("Bronze ingest complete for %s", years)


if __name__ == "__main__":
    main()
