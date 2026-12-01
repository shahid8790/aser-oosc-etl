"""Step 4 - Profile every survey year BEFORE loading it (schema-drift report).

For each data/raw/<year>/ folder it reports:
  - which file was matched to which logical table (and files nobody claimed)
  - for every canonical column: which raw column supplies it, or MISSING
  - new raw columns that no alias claims (candidates for new aliases)
  - which route can place a child in a district
  - (with --values) the distinct values of coded columns, to check yes/no and gender codes

Nothing is loaded. Exit code 1 if any year is blocked.

Run:  python 4_profile_sources.py                 # all years in data/raw/
      python 4_profile_sources.py --years 2014 2015 --values
"""
import argparse
import os
import sys
from pathlib import Path

import pandas as pd

from pipeline.logs import get_logger
from pipeline.schema import (SchemaError, alias_parts, discover_years, list_source_files, load_config,
                             match_files, parse_years, plan_year)
from pipeline.sources import read_columns, read_source

log = get_logger("profile")
CODED_TYPES = {"flag", "gender"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*", help="e.g. 2013 2014 or 2013,2014 (default: all)")
    ap.add_argument("--raw-root", default=os.getenv("RAW_ROOT", "data/raw"))
    ap.add_argument("--lake", default=os.getenv("LAKE_DIR", "lake"))
    ap.add_argument("--config", default="config/schema_map.yaml")
    ap.add_argument("--values", action="store_true", help="also profile values of coded columns (slower)")
    args = ap.parse_args()

    cfg = load_config(args.config)
    years = parse_years(args.years) or discover_years(args.raw_root)
    if not years:
        sys.exit(f"No year folders found in {args.raw_root}/ (expected e.g. {args.raw_root}/2012/)")

    registry, drift, values, presence = [], [], [], []
    blocked = []
    for year in years:
        year_dir = Path(args.raw_root) / str(year)
        log.info("==== %s ====", year)
        try:
            files, unmatched = match_files(list_source_files(year_dir), cfg, year)
        except SchemaError as e:
            log.error("%s", e)
            blocked.append(year)
            continue

        cols = {t: read_columns(f) for t, f in files.items()}
        plan = plan_year(year, files, unmatched, cols, cfg)

        for t in cfg["tables"]:
            presence.append({"year": year, "table": t, "file": files[t].name if t in files else ""})
        for f in unmatched:
            log.warning("unmatched file (ignored): %s", f.name)
        for t, f in files.items():
            cov = plan.coverage[t]
            claimed = {part: canon for canon, hits in cov.found.items() for raw in hits
                       for part in alias_parts(raw)}
            for raw in cols[t]:
                registry.append({"year": year, "table": t, "file": f.name,
                                 "raw_column": raw, "canonical_column": claimed.get(raw, "")})
        for t, cov in plan.coverage.items():
            for canon, spec in cfg["tables"][t]["columns"].items():
                hits = cov.found.get(canon, [])
                drift.append({"year": year, "table": t, "canonical_column": canon,
                              "required": spec["required"], "status": "found" if hits else "MISSING",
                              "matched_raw_columns": "|".join(hits)})
            if cov.unmapped and t in files:
                # columns read by a table that falls back to this file are not 'unmapped'
                borrowed = {raw for t2, c2 in plan.coverage.items()
                            if t2 not in files and cfg["tables"][t2].get("fallback_source") == t
                            for hits in c2.found.values() for h in hits for raw in alias_parts(h)}
                new_cols = [c for c in cov.unmapped if c not in borrowed]
                if new_cols:
                    log.info("%-14s new/unmapped columns: %s", t, ", ".join(new_cols[:15])
                             + (" ..." if len(new_cols) > 15 else ""))

        for w in plan.warnings:
            log.warning("%s", w)
        log.info("district routes: %s", plan.district_routes or "NONE")
        if plan.errors:
            for e in plan.errors:
                log.error("BLOCKED: %s", e)
            blocked.append(year)

        if args.values:
            values += profile_values(year, files, plan, cfg)

    meta = Path(args.lake) / "_meta"
    meta.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(registry).to_csv(meta / "schema_registry.csv", index=False)
    pd.DataFrame(drift).to_csv(meta / "drift_report.csv", index=False)
    pd.DataFrame(presence).to_csv(meta / "table_presence.csv", index=False)
    if values:
        pd.DataFrame(values).to_csv(meta / "value_profile.csv", index=False)

    print_matrix(pd.DataFrame(drift), pd.DataFrame(presence))
    log.info("Reports written to %s/", meta)
    if blocked:
        sys.exit(f"Blocked years: {blocked}. Fix config/schema_map.yaml and re-run.")
    log.info("All %d year(s) are ready to ingest.", len(years))


def profile_values(year, files, plan, cfg):
    rows = []
    for t in ("child", "household", "mother"):
        if t not in files:
            continue
        df = read_source(files[t])
        for canon, hits in plan.coverage[t].found.items():
            spec = cfg["tables"][t]["columns"][canon]
            if spec["type"] not in CODED_TYPES and canon != "status_code":
                continue
            for raw in [h for h in hits if len(alias_parts(h)) == 1]:
                vc = df[raw].fillna("<blank>").value_counts().head(12)
                for v, n in vc.items():
                    rows.append({"year": year, "table": t, "canonical_column": canon,
                                 "raw_column": raw, "value": v, "rows": int(n)})
    return rows


def print_matrix(drift: pd.DataFrame, presence: pd.DataFrame):
    if drift.empty:
        return
    print("\nTABLE FILES PER YEAR (blank = no file)")
    print(presence.pivot(index="table", columns="year", values="file").fillna("").to_string())
    d = drift.copy()
    d["cell"] = d.apply(lambda r: "ok" if r.status == "found" else ("REQ!" if r.required else "-"), axis=1)
    print("\nCANONICAL COLUMNS PER YEAR (ok = found, - = missing/NULL, REQ! = blocks the year)")
    print(d.pivot_table(index=["table", "canonical_column"], columns="year", values="cell",
                        aggfunc="first").fillna("").to_string())


if __name__ == "__main__":
    main()
