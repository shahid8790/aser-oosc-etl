"""Step 8 - Multi-year findings (reads PostgreSQL schema `gold`).

Comparable population for every trend: RURAL children aged 5-16 in the five regions
surveyed in all years (Balochistan, ICT, Khyber Pakhtunkhwa, Punjab, Sindh).
AJK and Gilgit-Baltistan are not in the 2025 sample; urban samples vary by year.

  A. Out-of-school trend, girls vs boys, never-enrolled vs dropout
  B. Provinces over time
  C. Household factors (risk ratio, latest year with data)
  D. Mother's schooling: the strongest household link
  E. Learning: class-5 children who can read a story / do division; govt vs private
  F. Age profile of dropout; adolescent girls
  G. Districts: persistent hotspots, most improved / worsened
  H. Data-comparability notes printed with the numbers

Caution: unweighted sample; associations, not causes.
Run:  python 8_explore_relationships.py
"""
import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import seaborn as sns  # noqa: E402

from db import get_engine  # noqa: E402

OUT = Path(os.getenv("MULTIYEAR_OUT", "outputs/multiyear"))
OUT.mkdir(parents=True, exist_ok=True)
engine = get_engine()
CORE = ("BALOCHISTAN", "ISLAMABAD CAPITAL TERRITORY", "KHYBER PAKHTUNKHWA", "PUNJAB", "SINDH")
WHERE = f"area = 'Rural' AND province_name IN {CORE}"
q = lambda sql: pd.read_sql(sql, engine)  # noqa: E731
pct = lambda s: (s * 100).round(1)  # noqa: E731


def save(name):
    plt.tight_layout()
    plt.savefig(OUT / name, dpi=110)
    plt.close()


def show(title, df):
    print(f"\n{title}\n{df.to_string()}")
    df.to_csv(OUT / (title.split(".")[0].strip() + ".csv"))


# ---- A. Trend ----------------------------------------------------------------
a = q(f"""
  SELECT year, COUNT(*) AS children,
         AVG(oosc_flag::float) AS oosc,
         AVG(CASE WHEN gender='F' THEN oosc_flag::float END) AS girls,
         AVG(CASE WHEN gender='M' THEN oosc_flag::float END) AS boys,
         SUM(dropped_out_flag)::float / NULLIF(SUM(oosc_flag),0) AS dropout_share_of_oosc
  FROM gold.fact_child WHERE {WHERE} GROUP BY year ORDER BY year""").set_index("year")
a["gap_pp"] = (a.girls - a.boys) * 100
show("A. Out-of-school rate (%), rural, 5 regions",
     pd.concat([a[["children"]], pct(a[["oosc", "girls", "boys", "dropout_share_of_oosc"]]), a[["gap_pp"]].round(1)], axis=1))
plt.figure(figsize=(9, 5))
for c, lab in [("girls", "Girls"), ("boys", "Boys"), ("oosc", "All")]:
    plt.plot(a.index, a[c] * 100, marker="o", label=lab)
plt.ylabel("% of children 5-16 out of school")
plt.title("Out-of-school children, rural Pakistan (5 regions), ASER 2012-2025")
plt.legend()
plt.axvspan(2019.5, 2021.5, color="grey", alpha=0.12)
plt.text(2020.5, plt.ylim()[1] * 0.95, "COVID-19", ha="center", fontsize=8)
save("A_trend.png")

# ---- B. Provinces ---------------------------------------------------------------
b = q(f"""SELECT province_name, year, AVG(oosc_flag::float) AS r FROM gold.fact_child
          WHERE {WHERE} GROUP BY 1, 2""").pivot(index="province_name", columns="year", values="r")
show("B. Out-of-school rate by province (%), rural", pct(b))
plt.figure(figsize=(10, 4))
sns.heatmap(pct(b), annot=True, fmt=".0f", cmap="Reds", cbar_kws={"label": "% out of school"})
plt.title("Out-of-school rate by province and year (rural)")
save("B_provinces.png")

# ---- C. Household factors (risk ratios) -------------------------------------------
f = q("SELECT * FROM gold.kpi_factor_year WHERE area_scope = 'Rural'")
rows = []
for (year, factor), g in f[f.factor.isin(["electricity", "toilet", "tv", "mother_went_to_school"])].groupby(["year", "factor"]):
    g = g.set_index("level")
    if not {"Yes", "No"} <= set(g.index):
        continue
    a1, n1, c1, n2 = g.loc["No", "oosc"], g.loc["No", "children"], g.loc["Yes", "oosc"], g.loc["Yes", "children"]
    if min(a1, c1) == 0:
        continue
    rr = (a1 / n1) / (c1 / n2)
    se = np.sqrt(1 / a1 - 1 / n1 + 1 / c1 - 1 / n2)
    rows.append({"year": year, "factor": factor, "rate_without_%": 100 * a1 / n1, "rate_with_%": 100 * c1 / n2,
                 "risk_ratio": rr, "ci_low": np.exp(np.log(rr) - 1.96 * se), "ci_high": np.exp(np.log(rr) + 1.96 * se)})
rr = pd.DataFrame(rows).round(2)
show("C. Household factors - OOSC rate without vs with (rural)", rr.set_index(["factor", "year"]).sort_index())
ht = f[f.factor == "house_type"].pivot_table(index="level", columns="year", values="oosc_rate")
show("C2. Out-of-school rate by house type (%), rural", pct(ht))

# ---- D. Mother's schooling -------------------------------------------------------------
d = f[f.factor == "mother_education_band"].pivot_table(index="level", columns="year", values="oosc_rate")
show("D. Out-of-school rate by mother's education (%), rural", pct(d))

# ---- E. Learning -------------------------------------------------------------------------
e = q(f"""
  SELECT year,
    AVG(CASE WHEN class_grade='5' THEN can_read_story END) AS class5_story,
    AVG(CASE WHEN class_grade='5' THEN can_do_division END) AS class5_division,
    AVG(CASE WHEN class_grade='5' THEN can_read_english_sentence END) AS class5_english,
    AVG(CASE WHEN class_grade='5' AND institution_type='Government' THEN can_read_story END) AS govt_class5_story,
    AVG(CASE WHEN class_grade='5' AND institution_type='Private' THEN can_read_story END) AS pvt_class5_story,
    AVG(CASE WHEN institution_type='Not enrolled' THEN can_read_story END) AS out_of_school_story
  FROM gold.fact_child WHERE {WHERE} GROUP BY year ORDER BY year""").set_index("year")
e["private_advantage_pp"] = ((e.pvt_class5_story - e.govt_class5_story) * 100).round(1)
show("E. Learning - class 5 children (%), rural", pd.concat([pct(e.drop(columns="private_advantage_pp")), e[["private_advantage_pp"]]], axis=1))
print("   note: 2025 reading/English results look unusually high for young children (test or coding change?) - compare with care")
plt.figure(figsize=(9, 5))
plt.plot(e.index, e.govt_class5_story * 100, marker="o", label="Government school")
plt.plot(e.index, e.pvt_class5_story * 100, marker="o", label="Private school")
plt.ylabel("% of class 5 children who can read a story")
plt.title("Learning: class 5 reading, government vs private (rural)")
plt.legend()
save("E_learning_govt_private.png")

# ---- F. Age profile ------------------------------------------------------------------------
fa = q(f"""SELECT age, AVG(dropped_out_flag::float) AS dropped,
                  AVG(CASE WHEN gender='F' THEN oosc_flag::float END) AS girls_oosc,
                  AVG(CASE WHEN gender='M' THEN oosc_flag::float END) AS boys_oosc
           FROM gold.fact_child WHERE {WHERE} GROUP BY age ORDER BY age""").set_index("age")
show("F. By age, all years pooled (%), rural", pct(fa))
fg = q(f"""SELECT year, age_band, AVG(oosc_flag::float) AS r FROM gold.fact_child
           WHERE {WHERE} AND gender='F' GROUP BY 1, 2""").pivot(index="age_band", columns="year", values="r")
show("F2. Girls out of school by age band (%), rural", pct(fg))

# ---- G. Districts -----------------------------------------------------------------------------
k = q("""SELECT k.year, k.district_key, k.children, k.oosc_rate, k.risk_tier, d.parent_district, d.in_every_year
         FROM gold.kpi_district_year k JOIN gold.dim_district d USING (district_key)
         WHERE k.area = 'Rural'""")
k = k[k.children >= 300]
years = k.year.nunique()
pers = (k.assign(high=k.risk_tier.eq("High")).groupby("district_key")
          .agg(years=("year", "nunique"), high_years=("high", "sum"), mean_rate=("oosc_rate", "mean")))
pers = pers[(pers.years >= years - 1) & (pers.high_years >= pers.years - 1)].sort_values("mean_rate", ascending=False)
show("G. Persistent hotspots - High tier in all (or all but one) survey years", pers.round(3))
piv = k.pivot_table(index="district_key", columns="year", values="oosc_rate")
first, last = piv.columns.min(), piv.columns.max()
ch = ((piv[last] - piv[first]) * 100).dropna().sort_values()
show(f"G2. District change {first}->{last} (pp, rural, n>=300) - most improved / worsened",
     pd.concat([ch.head(8), ch.tail(8)]).round(1).to_frame("change_pp"))
print("   note: district splits (e.g. Chaman from Killa Abdullah, 2021) change district samples - see dim_district.parent_district")

# ---- H. District priority list (governed output for planners) ---------------------------
pr = q("""SELECT p.priority_rank, d.district_name, d.province_name, p.priority_tier, p.priority_score,
                 p.main_driver, p.data_check, p.recent_from_year || '-' || p.latest_year AS surveys_pooled,
                 p.children, ROUND(CAST(p.oosc_rate * 100 AS NUMERIC), 1) AS oosc_rate_pct,
                 ROUND(CAST(p.oosc_rate_ci_low * 100 AS NUMERIC), 1) AS ci_low_pct, ROUND(CAST(p.oosc_rate_ci_high * 100 AS NUMERIC), 1) AS ci_high_pct,
                 p.gender_gap_pp, p.change_pp, ROUND(CAST(p.learning_poverty * 100 AS NUMERIC), 1) AS class5_cannot_read_story_pct,
                 p.learning_year
          FROM gold.kpi_district_priority p JOIN gold.dim_district d USING (district_key)
          ORDER BY p.priority_rank""")
pr.to_csv(OUT / "district_priority_list.csv", index=False)
print("\nH. DISTRICT PRIORITY LIST - top 20 (full list: district_priority_list.csv)")
print(pr.head(20)[["priority_rank", "district_name", "province_name", "priority_score", "main_driver",
                   "oosc_rate_pct", "gender_gap_pp", "class5_cannot_read_story_pct", "data_check"]].to_string(index=False))
print("   method: config/schema_map.yaml settings.priority and docs/MODEL.md section 4")

print(f"\nSaved CSVs and charts to {OUT}/")
