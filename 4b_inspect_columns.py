"""Step 4b - Find the meaning of CODED columns (c001, h002, ...) from the data itself.

From 2016 on, ASER files use codes instead of names. This script reads each year's
child and household files and reports, per column: how full it is, how many distinct
values, numeric range and the most common values. It then suggests:
  - AGE candidates      (whole numbers, roughly 2-20)
  - GENDER candidates   (2-3 distinct values)
  - STATUS candidates   (2-6 distinct values: enrolled / never / dropped out?)
  - ID candidates       (unique per row)
  - JOIN KEYS between child and household files (single or two-column keys)

Nothing is loaded and no config is changed. Confirm every suggestion against the
questionnaire or coding manual before adding it to config/schema_map.yaml.

Run:  python 4b_inspect_columns.py --years 2016 2018
Output: lake/_meta/inspection_<year>.txt  and  lake/_meta/column_inspection.csv
"""
import argparse
import itertools
import os
from pathlib import Path

import pandas as pd

from pipeline.schema import (SchemaError, alias_parts, column_coverage, discover_years, list_source_files,
                             load_config, match_files, parse_years)
from pipeline.sources import read_source

TABLES = ["child", "household", "village", "district"]


def profile(df: pd.DataFrame, table: str, year: int) -> pd.DataFrame:
    rows = []
    n = len(df)
    for c in df.columns:
        s = df[c]
        nn = s.notna().sum()
        num = pd.to_numeric(s, errors="coerce")
        num_ok = num.notna().sum()
        distinct = s.nunique(dropna=True)
        top = s.value_counts(dropna=True).head(6)
        rows.append({
            "year": year, "table": table, "column": c,
            "non_null_pct": round(100 * nn / n, 1) if n else 0,
            "distinct": int(distinct),
            "unique_ratio": round(distinct / nn, 4) if nn else 0,
            "numeric_pct": round(100 * num_ok / nn, 1) if nn else 0,
            "is_int": bool(num_ok and (num.dropna() % 1 == 0).all()),
            "min": num.min() if num_ok else None, "max": num.max() if num_ok else None,
            "median": num.median() if num_ok else None,
            "top_values": "; ".join(f"{v} ({k:,})" for v, k in top.items()),
        })
    return pd.DataFrame(rows)


def guesses(p: pd.DataFrame) -> dict[str, pd.DataFrame]:
    full = p["non_null_pct"] >= 50
    return {
        "AGE candidates": p[full & (p.numeric_pct >= 95) & p.is_int & (p["min"] >= 0) & (p["max"] <= 25)
                            & p.distinct.between(8, 26)],
        "GENDER candidates": p[(p.non_null_pct >= 90) & p.distinct.between(2, 3)],
        "STATUS candidates (enrolled / never / dropped?)": p[full & p.distinct.between(2, 6)],
        "ID candidates (unique per row)": p[(p.non_null_pct >= 99) & (p.unique_ratio >= 0.99)],
    }


def join_keys(child: pd.DataFrame, hh: pd.DataFrame, out: list[str]) -> None:
    common = [c for c in child.columns if c in hh.columns and not c.startswith("_")]
    out.append(f"\nColumns in BOTH child and household files: {', '.join(common) or 'none'}")
    if not common:
        return
    cand = []
    for k in range(1, 4):
        for cols in itertools.combinations(common, k):
            h = hh[list(cols)].dropna()
            if h.empty:
                continue
            unique_in_hh = not h.duplicated().any()
            if not unique_in_hh:
                continue
            hk = set(map(tuple, h.astype(str).values))
            ck = child[list(cols)].dropna().astype(str)
            if ck.empty:
                continue
            cover = sum(tuple(r) in hk for r in ck.values) / len(child)
            cand.append((cover, k, cols))
        if any(c[0] > 0.95 for c in cand):
            break  # a good small key exists; don't try bigger ones
    out.append("Household key candidates (unique in household file; % of child rows that find their household):")
    for cover, k, cols in sorted(cand, key=lambda x: (-x[0], x[1]))[:8]:
        out.append(f"   {'+'.join(cols):45s} {cover:7.1%}")
    if not cand:
        out.append("   none found - the files may link through a column with different names")


def child_key(child: pd.DataFrame, hh_cols, out: list[str]) -> None:
    """Is there a single unique child id, or is it 'household key + child number'?"""
    singles = [c for c in child.columns if not c.startswith("_") and child[c].notna().all()
               and not child[c].duplicated().any()]
    out.append(f"\nUnique single columns in the child file: {', '.join(singles) or 'none'}")
    if singles:
        return
    common = [c for c in child.columns if c in hh_cols and not c.startswith("_")]
    small = [c for c in child.columns if c not in common and not c.startswith("_")
             and 1 < child[c].nunique() <= 40 and child[c].notna().mean() > 0.99][:15]
    found = []
    for k in (1, 2):
        for base in itertools.combinations(common, k):
            for s in small:
                cols = [*base, s]
                if not child[cols].duplicated().any():
                    found.append("+".join(cols))
        if found:
            break
    out.append("Composite child-id candidates (household key + child counter): "
               + (", ".join(found[:8]) or "none"))


def key_values(df, alias):
    parts = alias_parts(alias)
    v = df[parts].astype("string").apply(lambda c: c.str.replace(r"\.0+$", "", regex=True))
    return v.agg("_".join, axis=1) if len(parts) > 1 else v[parts[0]]


def configured_key_check(child, hh, cfg, year, out):
    """Does the CONFIGURED child.household_id find a row in the household file?"""
    c_cov = column_coverage("child", child.columns, cfg, year)
    h_cov = column_coverage("household", hh.columns, cfg, year)
    ck, hk = c_cov.found.get("household_id"), h_cov.found.get("household_id")
    out.append("\nCONFIGURED household key check:")
    if not ck or not hk:
        out.append(f"   child key {ck}, household key {hk} -> not configured yet")
        return
    cvals = key_values(child, ck[0]).dropna()
    hvals = set(key_values(hh, hk[0]).dropna())
    share = cvals.isin(hvals).mean() if len(cvals) else 0
    out.append(f"   child.{ck[0]} -> household.{hk[0]}: {share:.1%} of children find their household "
               f"({'OK' if share >= 0.95 else 'WRONG KEY?'})")
    if share < 0.95:  # suggest a better household column
        best = []
        for c in hh.columns:
            col = key_values(hh, c).dropna()
            if len(col) and col.is_unique:
                best.append((cvals.isin(set(col)).mean(), c))
        for sh, c in sorted(best, reverse=True)[:5]:
            out.append(f"      try household.{c}: {sh:.1%}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", nargs="*")
    ap.add_argument("--raw-root", default=os.getenv("RAW_ROOT", "data/raw"))
    ap.add_argument("--lake", default=os.getenv("LAKE_DIR", "lake"))
    ap.add_argument("--config", default="config/schema_map.yaml")
    args = ap.parse_args()
    cfg = load_config(args.config)
    meta = Path(args.lake) / "_meta"
    meta.mkdir(parents=True, exist_ok=True)
    all_profiles = []

    for year in parse_years(args.years) or discover_years(args.raw_root):
        out = [f"===================== {year} ====================="]
        try:
            files, unmatched = match_files(list_source_files(Path(args.raw_root) / str(year)), cfg, year)
        except SchemaError as e:
            out.append(f"FILE MATCHING ERROR: {e}")
            print("\n".join(out))
            continue
        dfs = {}
        for t in TABLES:
            if t in files:
                print(f"reading {year} {t}: {files[t].name} ...", flush=True)
                dfs[t] = read_source(files[t])
                out.append(f"{t:10s} <- {files[t].name}  ({len(dfs[t]):,} rows, {dfs[t].shape[1]} columns)")
        out.append(f"unmatched files: {', '.join(f.name for f in unmatched) or 'none'}")

        for t, df in dfs.items():
            p = profile(df, t, year)
            all_profiles.append(p)
            if t != "child":
                continue
            for title, g in guesses(p).items():
                out.append(f"\n{t.upper()} {title}:")
                for r in g.head(25).itertuples():
                    rng = f"{r.min:g}-{r.max:g}" if pd.notna(r.min) else "text"
                    out.append(f"   {r.column:22s} full {r.non_null_pct:5.1f}%  distinct {r.distinct:6,}  "
                               f"range {rng:12s} top: {r.top_values[:70]}")
                if g.empty:
                    out.append("   none")
        if "child" in dfs and "household" in dfs:
            join_keys(dfs["child"], dfs["household"], out)
        if "child" in dfs:
            child_key(dfs["child"], dfs.get("household", pd.DataFrame()).columns, out)
        if "child" in dfs and "household" in dfs:
            configured_key_check(dfs["child"], dfs["household"], cfg, year, out)

        text = "\n".join(out)
        print(text)
        (meta / f"inspection_{year}.txt").write_text(text, encoding="utf-8")

    if all_profiles:
        pd.concat(all_profiles).to_csv(meta / "column_inspection.csv", index=False)
        print(f"\nSaved {meta}/inspection_<year>.txt and {meta}/column_inspection.csv")


if __name__ == "__main__":
    main()
