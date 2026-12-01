"""Step 11 export: runs on a tiny SQLite copy of the gold tables and checks that
the dashboard data reconciles with the fact table."""
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def make_gold(path: Path):
    rows = []
    for year in (2019, 2021):
        for i in range(40):
            oosc = int(i % 4 == 0)
            rows.append({"year": year, "district_key": "SHERANI" if i < 20 else "LAHORE",
                         "province_name": "BALOCHISTAN" if i < 20 else "PUNJAB", "area": "Rural",
                         "age": 5 + i % 12, "age_band": "6-10 (primary)", "gender": "F" if i % 2 else "M",
                         "enrollment_status": "never_enrolled" if oosc else "enrolled", "oosc_flag": oosc,
                         "never_enrolled_flag": oosc, "dropped_out_flag": 0,
                         "institution_type": "Not enrolled" if oosc else "Government",
                         "class_grade": None if oosc else "5", "can_read_story": i % 3 == 0,
                         "can_do_division": i % 5 == 0, "can_read_english_sentence": i % 7 == 0,
                         "electricity": "Yes" if i % 3 else "No", "toilet": "Yes", "tv": "No", "house_owned": "Yes",
                         "house_type": "Kacha", "mother_went_to_school": "No" if oosc else "Yes",
                         "mother_education_band": "None" if oosc else "Primary (1-5)"})
    con = sqlite3.connect(path)
    pd.DataFrame(rows).to_sql("fact_child", con, index=False)
    pd.DataFrame([{"district_key": k, "district_name": k.title(), "province_name": p, "parent_district": k.title(),
                   "first_year": 2019, "last_year": 2021, "years_present": 2}
                  for k, p in (("SHERANI", "Balochistan"), ("LAHORE", "Punjab"))]).to_sql("dim_district", con, index=False)
    pd.DataFrame([{"district_key": "SHERANI", "priority_rank": 1, "priority_tier": "Priority 1", "priority_score": 90.0,
                   "main_driver": "High out-of-school rate", "data_check": "OK", "oosc": 10, "children": 40}]
                 ).to_sql("kpi_district_priority", con, index=False)
    pd.DataFrame([{"run_at": "2026-01-01T00:00:00", "year": y, "gate": "G1 clean + rejected = raw", "detail": "ok",
                   "passed": 1} for y in (2019, 2021)]).to_sql("quality_gates", con, index=False)
    pd.DataFrame([{"year": 2019, "reject_reason": "age_out_of_scope", "rows": 3}]).to_sql("dq_rejections", con, index=False)
    con.commit()
    return len(rows)


def test_export_reconciles(tmp_path):
    n = make_gold(tmp_path / "gold.db")
    out = tmp_path / "web"
    r = subprocess.run([sys.executable, str(ROOT / "11_export_dashboard_data.py"), "--sqlite", str(tmp_path / "gold.db"),
                        "--out", str(out)], cwd=ROOT, capture_output=True, text=True, env={"LOG_DIR": str(tmp_path / "logs"), "PATH": ""})
    assert r.returncode == 0, r.stderr
    js = (out / "dashboard.js").read_text()
    assert js.startswith("window.ASER_DATA=")
    d = json.loads((out / "dashboard.json").read_text())
    nat = pd.DataFrame(d["national"]["rows"], columns=d["national"]["cols"])
    assert nat[nat.scope == "all"].children.sum() == n                     # every child counted once
    assert nat[nat.scope == "comparable"].children.sum() == n              # both provinces are "comparable"
    dy = pd.DataFrame(d["district_year"]["rows"], columns=d["district_year"]["cols"])
    assert dy.children.sum() == n and dy.oosc.sum() == nat[nat.scope == "all"].oosc.sum()
    assert d["meta"]["years"] == [2019, 2021] and d["meta"]["latest_year"] == 2021
    assert d["priority"]["rows"][0][0] == "SHERANI"
    assert "live_day" not in d                                             # optional tables are skipped, not fatal
