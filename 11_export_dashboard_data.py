"""Step 11 - Export the dashboard data (PostgreSQL gold -> web/data/dashboard.js).

The web dashboard (web/index.html) is a static HTML/CSS/JavaScript app. This step
aggregates the gold tables into one small data file it reads, so the dashboard opens
by double-click (no server, no internet) and contains no child-level records.

  web/data/dashboard.js    window.ASER_DATA = {...}   (used by index.html)
  web/data/dashboard.json  same content, for other tools

Populations (as everywhere in the project):
  comparable = rural children 5-16 in the five regions surveyed every year
  rural      = rural children 5-16, all regions (district pages)

Run:  python 11_export_dashboard_data.py
      python 11_export_dashboard_data.py --sqlite test_gold.db     # test copy of the gold tables
"""
import argparse
import json
import math
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pandas as pd

from pipeline.logs import get_logger

log = get_logger("export_dashboard")
CORE = ("BALOCHISTAN", "ISLAMABAD CAPITAL TERRITORY", "KHYBER PAKHTUNKHWA", "PUNJAB", "SINDH")
COMPARABLE = f"area = 'Rural' AND province_name IN {CORE}"
RURAL = "area = 'Rural'"
FACTORS = ["electricity", "toilet", "tv", "house_owned", "house_type", "mother_went_to_school",
           "mother_education_band"]

COUNTS = """COUNT(*) AS children, SUM(oosc_flag) AS oosc,
  SUM(CASE WHEN gender = 'F' THEN 1 ELSE 0 END) AS girls,
  SUM(CASE WHEN gender = 'F' THEN oosc_flag ELSE 0 END) AS girls_oosc,
  SUM(CASE WHEN gender = 'M' THEN 1 ELSE 0 END) AS boys,
  SUM(CASE WHEN gender = 'M' THEN oosc_flag ELSE 0 END) AS boys_oosc,
  SUM(never_enrolled_flag) AS never, SUM(dropped_out_flag) AS dropped"""

CLASS5 = """SUM(CASE WHEN class_grade = '5' AND can_read_story IS NOT NULL THEN 1 ELSE 0 END) AS c5n,
  SUM(CASE WHEN class_grade = '5' THEN can_read_story ELSE 0 END) AS c5story,
  SUM(CASE WHEN class_grade = '5' AND can_do_division IS NOT NULL THEN 1 ELSE 0 END) AS c5dn,
  SUM(CASE WHEN class_grade = '5' THEN can_do_division ELSE 0 END) AS c5div"""


def share(col, yes):
    return (f"SUM(CASE WHEN {col} IN ({yes}) THEN 1 ELSE 0 END) AS {col}_yes, "
            f"SUM(CASE WHEN {col} <> 'Unknown' THEN 1 ELSE 0 END) AS {col}_known")


def connect(sqlite_path):
    if sqlite_path:  # test mode: a SQLite file with the gold tables, attached as schema "gold"
        con = sqlite3.connect(":memory:")
        con.execute("ATTACH DATABASE ? AS gold", (str(sqlite_path),))
        return con
    from db import get_engine
    return get_engine()


def compact(df: pd.DataFrame, digits=4) -> dict:
    def clean(v):
        if v is None or v is pd.NaT or v is pd.NA or (isinstance(v, float) and math.isnan(v)):
            return None
        if isinstance(v, (pd.Timestamp, datetime, date)):  # PostgreSQL timestamps -> text
            return v.isoformat(sep=" ", timespec="seconds") if isinstance(v, datetime) else v.isoformat()
        if isinstance(v, Decimal):  # PostgreSQL NUMERIC
            v = float(v)
        if isinstance(v, float):
            return round(v, digits) if not v.is_integer() else int(v)
        if hasattr(v, "item"):
            return clean(v.item())
        return v
    return {"cols": list(df.columns), "rows": [[clean(v) for v in r] for r in df.itertuples(index=False)]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="web/data")
    ap.add_argument("--sqlite", help="test mode: SQLite file holding the gold tables")
    args = ap.parse_args()
    con = connect(args.sqlite)
    q = lambda sql: pd.read_sql(sql, con)  # noqa: E731
    data = {}

    def opt(name, sql):
        try:
            data[name] = compact(q(sql))
        except Exception as e:  # optional tables (school supply, live feed) may not exist
            log.warning("skip %s (%s)", name, str(e).splitlines()[0][:90])

    log.info("national and province trends")
    nat = []
    for scope, where in (("comparable", COMPARABLE), ("rural", RURAL), ("all", "1 = 1")):
        d = q(f"SELECT year, {COUNTS}, {CLASS5} FROM gold.fact_child WHERE {where} GROUP BY year ORDER BY year")
        d.insert(0, "scope", scope)
        nat.append(d)
    data["national"] = compact(pd.concat(nat))
    data["provinces"] = compact(q(f"""SELECT year, province_name AS province, {COUNTS}, {CLASS5}
        FROM gold.fact_child WHERE {RURAL} AND province_name <> 'UNKNOWN' GROUP BY year, province_name"""))

    log.info("districts")
    data["district_year"] = compact(q(f"""SELECT year, district_key AS k, {COUNTS}, {CLASS5},
        {share('electricity', "'Yes'")}, {share('toilet', "'Yes'")}, {share('tv', "'Yes'")},
        {share('mother_went_to_school', "'Yes'")}, {share('house_type', "'Kacha'")}
        FROM gold.fact_child WHERE {RURAL} AND district_key <> 'UNRESOLVED' GROUP BY year, district_key"""))
    data["district_detail"] = compact(q(f"""SELECT year, district_key AS k, age_band AS band, gender AS g,
        COUNT(*) AS n, SUM(oosc_flag) AS o, SUM(dropped_out_flag) AS d
        FROM gold.fact_child WHERE {RURAL} AND district_key <> 'UNRESOLVED' AND gender IN ('F', 'M')
        GROUP BY year, district_key, age_band, gender"""))
    data["dim_district"] = compact(q("""SELECT district_key AS k, district_name AS name, province_name AS province,
        parent_district AS parent, first_year, last_year, years_present FROM gold.dim_district
        WHERE district_key <> 'UNRESOLVED'"""))
    data["priority"] = compact(q("SELECT * FROM gold.kpi_district_priority ORDER BY priority_rank"))

    log.info("equity, drivers, learning")
    data["age"] = compact(q(f"""SELECT year, age, gender AS g, COUNT(*) AS n, SUM(oosc_flag) AS o,
        SUM(never_enrolled_flag) AS ne, SUM(dropped_out_flag) AS d
        FROM gold.fact_child WHERE {COMPARABLE} AND gender IN ('F', 'M') GROUP BY year, age, gender"""))
    parts = [q(f"""SELECT year, '{f}' AS factor, {f} AS level, COUNT(*) AS n, SUM(oosc_flag) AS o,
        SUM(CASE WHEN gender = 'F' THEN 1 ELSE 0 END) AS gn, SUM(CASE WHEN gender = 'F' THEN oosc_flag ELSE 0 END) AS go
        FROM gold.fact_child WHERE {COMPARABLE} GROUP BY year, {f}""") for f in FACTORS]
    data["factors"] = compact(pd.concat(parts))
    data["learning_type"] = compact(q(f"""SELECT year, institution_type AS type, gender AS g,
        COUNT(can_read_story) AS sn, SUM(can_read_story) AS s,
        COUNT(can_do_division) AS dn, SUM(can_do_division) AS dv,
        COUNT(can_read_english_sentence) AS en, SUM(can_read_english_sentence) AS e,
        SUM(CASE WHEN class_grade = '5' AND can_read_story IS NOT NULL THEN 1 ELSE 0 END) AS c5n,
        SUM(CASE WHEN class_grade = '5' THEN can_read_story ELSE 0 END) AS c5s
        FROM gold.fact_child WHERE {COMPARABLE} AND gender IN ('F', 'M') GROUP BY year, institution_type, gender"""))
    data["learning_class"] = compact(q(f"""SELECT year, class_grade AS cls, COUNT(can_read_story) AS n,
        SUM(can_read_story) AS s, COUNT(can_do_division) AS dn, SUM(can_do_division) AS dv
        FROM gold.fact_child WHERE {COMPARABLE} AND class_grade IS NOT NULL GROUP BY year, class_grade"""))

    log.info("data quality and coverage")
    data["coverage"] = compact(q("""SELECT year, COUNT(DISTINCT district_key) AS districts, COUNT(*) AS children,
        SUM(CASE WHEN area = 'Rural' THEN 1 ELSE 0 END) AS rural, SUM(CASE WHEN area = 'Urban' THEN 1 ELSE 0 END) AS urban,
        COUNT(DISTINCT province_name) AS provinces FROM gold.fact_child GROUP BY year ORDER BY year"""))
    gates = q("SELECT run_at, year, gate, detail, passed FROM gold.quality_gates")
    if len(gates):
        gates["passed"] = gates["passed"].astype(bool)
        latest = gates.groupby("year")["run_at"].transform("max")
        data["gates"] = compact(gates[gates.run_at == latest].sort_values(["year", "gate"]))
    data["rejections"] = compact(q("SELECT year, reject_reason AS reason, rows FROM gold.dq_rejections"))
    opt("school_supply", "SELECT * FROM gold.kpi_school_supply")
    opt("live_day", "SELECT * FROM gold.events_district_day")
    opt("live_rejections", "SELECT * FROM gold.events_rejections")
    opt("live_batches", "SELECT * FROM gold.stream_batches ORDER BY batch_id")

    yi = data["national"]["cols"].index("year")
    years = sorted({int(r[yi]) for r in data["national"]["rows"]})
    data["meta"] = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "years": years, "latest_year": years[-1], "first_year": years[0],
        "comparable_regions": ["Balochistan", "Islamabad Capital Territory", "Khyber Pakhtunkhwa", "Punjab", "Sindh"],
        "learning_caution_years": [2023, 2025], "dropout_caution_years": [2025],
        "source": "ASER Pakistan 2012-2025 (Idara-e-Taleem-o-Aagahi), released files; unweighted sample",
    }

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, separators=(",", ":"), allow_nan=False)
    (out / "dashboard.json").write_text(text, encoding="utf-8")
    (out / "dashboard.js").write_text("window.ASER_DATA=" + text + ";\n", encoding="utf-8")
    log.info("wrote %s/dashboard.js (%.0f KB) - open web/index.html", out, len(text) / 1024)


if __name__ == "__main__":
    main()
