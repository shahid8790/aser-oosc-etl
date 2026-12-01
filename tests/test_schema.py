"""Unit tests for schema resilience (no database, Spark or data files needed).

tests/aser_layouts.json holds the REAL file names and column headers of ASER
2012-2025 (no survey answers), so every year's mapping is tested as it really is.

Run:  python -m pytest -q
"""
import copy
import json
from pathlib import Path

import pytest

from pipeline.schema import (SchemaError, column_coverage, load_config, load_district_aliases,
                             match_files, normalize_alias, normalize_district_name, parse_years,
                             plan_year, sanitize, sanitize_columns, validate_config)

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(ROOT / "config" / "schema_map.yaml")
LAYOUTS = {int(y): v for y, v in json.loads((ROOT / "tests" / "aser_layouts.json").read_text()).items()}
YEARS = sorted(LAYOUTS)


# ---- names ---------------------------------------------------------------------
def test_sanitize():
    assert sanitize(" Child Age ") == "child_age"
    assert sanitize_columns(["Age", "age ", "Year"]) == ["age", "age_2", "src_year"]


def test_alias_syntax():
    assert normalize_alias("PSU + HHID") == "psu+hhid"
    assert normalize_alias("ReadingBeginner|ReadingStory") == "readingbeginner|readingstory"


def test_parse_years():
    assert parse_years(["2014", "2013,2015"]) == [2013, 2014, 2015]
    assert parse_years(None) == []


# ---- every real year --------------------------------------------------------------
@pytest.mark.parametrize("year", YEARS)
def test_real_year_files_match_and_plan_is_ready(year):
    lay = LAYOUTS[year]
    files, _ = match_files([Path(f) for f in lay["files"]], CFG, year)
    assert set(files) == set(lay["columns"]), f"{year}: matched tables changed"
    plan = plan_year(year, files, [], lay["columns"], CFG)
    assert plan.ok, plan.errors
    assert plan.district_routes, f"{year}: no district route"


@pytest.mark.parametrize("year", YEARS)
def test_real_year_has_core_and_learning_columns(year):
    cov = column_coverage("child", LAYOUTS[year]["columns"]["child"], CFG, year)
    for col in ("child_id", "household_id", "age", "gender", "reading_level", "math_level", "english_level"):
        assert col in cov.found, f"{year}: {col} not mapped"
    has_status = "status_code" in cov.found or {"flag_never", "flag_enrolled"} <= set(cov.found)
    assert has_status, f"{year}: no enrollment status"


def test_specific_verified_mappings():
    assert column_coverage("child", LAYOUTS[2016]["columns"]["child"], CFG, 2016).found["age"] == ["c001"]
    assert column_coverage("child", LAYOUTS[2023]["columns"]["child"], CFG, 2023).found["status_code"] == ["c05"]
    assert column_coverage("child", LAYOUTS[2025]["columns"]["child"], CFG, 2025).found["child_id"] == ["psu+hhid+cid"]
    hh16 = column_coverage("household", LAYOUTS[2016]["columns"]["household"], CFG, 2016).found
    assert hh16["electricity"] == ["h004"] and hh16["tv"] == ["h005"] and hh16["toilet"] == ["h006"]
    c12 = column_coverage("child", LAYOUTS[2012]["columns"]["child"], CFG, 2012).found
    assert c12["reading_level"][0].startswith("readingbeginner|")


def test_2012_overrides_do_not_leak_into_other_years():
    c13 = column_coverage("child", LAYOUTS[2013]["columns"]["child"], CFG, 2013).found
    assert c13["reading_level"] == ["readinghighestlevel"]


def test_2015_household_and_mother_come_from_child_file():
    lay = LAYOUTS[2015]
    files, _ = match_files([Path(f) for f in lay["files"]], CFG, 2015)
    assert files["child"].name == "2HouseholdSurvey.csv" and "household" not in files
    plan = plan_year(2015, files, [], lay["columns"], CFG)
    assert "electricity" in plan.coverage["household"].found
    assert "mother_went_to_school" in plan.coverage["mother"].found


# ---- failure modes ---------------------------------------------------------------
def test_two_files_for_one_table_is_an_error():
    with pytest.raises(SchemaError):
        match_files([Path("child_a.xlsx"), Path("child_b.xlsx")], CFG, 2030)


def test_override_resolves_ambiguity():
    cfg = copy.deepcopy(CFG)
    cfg["file_overrides"][2030] = {"child": "child_b.xlsx"}
    files, unmatched = match_files([Path("child_a.xlsx"), Path("child_b.xlsx")], cfg, 2030)
    assert files["child"].name == "child_b.xlsx" and [f.name for f in unmatched] == ["child_a.xlsx"]


def test_missing_required_column_blocks_year():
    cols = copy.deepcopy(LAYOUTS[2025]["columns"])
    cols["child"].remove("c1")                     # age gone
    files = {t: Path(f"{t}.xlsx") for t in cols}
    plan = plan_year(2025, files, [], cols, CFG)
    assert not plan.ok and any("age" in e for e in plan.errors)


def test_composite_key_needs_every_part():
    assert "household_id" in column_coverage("household", ["psu", "hhid"], CFG, 2025).found
    assert "household_id" in column_coverage("household", ["psu"], CFG, 2025).missing


def test_new_unknown_year_uses_aliases_only():
    cov = column_coverage("child", ["hhcid", "hhid", "childage", "gender", "educationstatus"], CFG, 2030)
    assert cov.missing_required == []


def test_district_normalization_and_aliases(tmp_path):
    assert normalize_district_name(" D.G. Khan ") == "D G KHAN"
    p = tmp_path / "a.csv"
    p.write_text("variant,canonical\nD.G. Khan,Dera Ghazi Khan\n", encoding="utf-8")
    assert load_district_aliases(p) == {"D G KHAN": "DERA GHAZI KHAN"}
    real = load_district_aliases(ROOT / "config" / "district_aliases.csv")
    assert real["GOTKI"] == "GHOTKI" and real["BOLAN"] == "KACHHI"


def test_duplicate_alias_in_config_rejected():
    bad = {"tables": {"child": {"columns": {
        "a": {"type": "int", "aliases": ["x"]}, "b": {"type": "int", "aliases": ["X"]}}}}}
    with pytest.raises(SchemaError):
        validate_config(bad)
