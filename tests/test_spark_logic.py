"""Spark unit tests for the decoding rules in spark/6_silver_gold.py.

Skipped automatically where PySpark or Java is missing; they run on your PC.
"""
import importlib.util
from pathlib import Path

import pytest

pyspark = pytest.importorskip("pyspark")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def spark():
    from pyspark.sql import SparkSession
    try:
        s = (SparkSession.builder.master("local[1]").appName("tests")
             .config("spark.sql.ansi.enabled", "false")
             .config("spark.ui.enabled", "false").getOrCreate())
    except Exception as e:  # e.g. no Java
        pytest.skip(f"Spark not available: {e}")
    yield s
    s.stop()


@pytest.fixture(scope="module")
def job():
    spec = importlib.util.spec_from_file_location("silver_gold", ROOT / "spark" / "6_silver_gold.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def cfg():
    from pipeline.schema import load_config
    return load_config(ROOT / "config" / "schema_map.yaml")


def test_one_hot_level_and_composite_key(spark, job):
    from pyspark.sql import functions as F
    df = spark.createDataFrame([("1", None, "1", "P1", "7"), (None, None, None, "P2", None)],
                               "a STRING, b STRING, c STRING, psu STRING, hhid STRING")
    out = df.select(job.alias_expr("a|b|c").alias("lvl"), job.alias_expr("psu+hhid").alias("key")).collect()
    assert out[0]["lvl"] == "3" and out[0]["key"] == "P1_7"
    assert out[1]["lvl"] is None and out[1]["key"] is None


def test_gender_decoded_per_year(spark, job, cfg):
    from pyspark.sql import functions as F
    spec = cfg["tables"]["child"]["columns"]["gender"]
    df = spark.createDataFrame([(2021, "1"), (2019, "1"), (2025, "2"), (2012, "M"), (2016, "-1")],
                               "year INT, g STRING")
    got = [r["x"] for r in df.select(job.typed(F.col("g"), spec, cfg["settings"]).alias("x")).collect()]
    assert got == ["M", "F", "F", "M", "F"]


def test_area_and_flags(spark, job, cfg):
    from pyspark.sql import functions as F
    st = cfg["settings"]
    area = cfg["tables"]["child"]["columns"]["area"]
    flag = cfg["tables"]["household"]["columns"]["electricity"]
    df = spark.createDataFrame([(2019, "2", "-1"), (2025, "2", "0"), (2023, "rural", "Yes")],
                               "year INT, a STRING, f STRING")
    rows = df.select(job.typed(F.col("a"), area, st).alias("a"), job.typed(F.col("f"), flag, st).alias("f")).collect()
    assert [r["a"] for r in rows] == ["Rural", "Urban", "Rural"]
    assert [r["f"] for r in rows] == [1, 0, 1]


def test_institution_labels_and_class(spark, job, cfg):
    from pyspark.sql import functions as F
    spec = cfg["tables"]["child"]["columns"]["institution"]
    df = spark.createDataFrame([("1", "05"), ("2.0", "KACHI"), ("9", "XX")], "i STRING, c STRING")
    rows = df.select(job.typed(F.col("i"), spec, cfg["settings"]).alias("i"),
                     job.class_label(F.col("c")).alias("c")).collect()
    assert [r["i"] for r in rows] == ["Government", "Private", "9"]
    assert [r["c"] for r in rows] == ["5", "Pre-primary", "Other"]


def test_event_rules_quarantine(spark):
    from pyspark.sql import functions as F
    from pipeline.events import RULES
    import importlib
    spec = importlib.util.spec_from_file_location("stream", ROOT / "spark" / "10_stream_events.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    df = spark.createDataFrame(
        [("e1", "2026-01-01T10:00:00+00:00", 9, "M", "enrolled", 3, None, True, False),
         ("e2", "2026-01-01T10:00:00+00:00", 45, "M", "enrolled", 3, None, True, False),
         ("e3", "2026-01-01T10:00:00+00:00", 9, "M", "enrolled", 3, None, False, False),
         ("e4", "2026-01-01T10:00:00+00:00", 9, "M", "enrolled", 3, None, True, True)],
        "event_id STRING, event_time STRING, child_age INT, child_gender STRING, enrollment_status STRING, "
        "reading_level INT, _corrupt_record STRING, known_district BOOLEAN, is_duplicate BOOLEAN")
    got = [r["r"] for r in df.select(mod.reject_reason().alias("r")).orderBy("event_id").collect()]
    assert got == [None, "bad_age", "unknown_district", "duplicate_event"]
