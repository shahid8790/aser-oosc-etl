"""Step 6 - SILVER and GOLD layers with PySpark (ASER 2012-2025, schema-resilient).

bronze (text, per-year columns)
  -> silver/child, silver/child_rejected, silver/household        canonical names, typed
  -> gold/fact_child, gold/fact_household                         star-schema facts
  -> gold/dim_district, dim_year, dim_age                         dimensions
  -> gold/kpi_district_year, kpi_factor_year, kpi_learning_year,
     kpi_school_supply                                            KPI tables
  -> _meta/quality_gates, gold/dq_rejections                      data-quality evidence

Schema resilience (all driven by config/schema_map.yaml)
  * Bronze is read with mergeSchema, so years with different columns line up.
  * A canonical column = COALESCE of its aliases; a year override names the exact
    column for that year; composite keys (psu+hhid) and one-hot level sets
    (readingbeginner|...|readingstory) are supported.
  * Each year's codes are decoded with that year's code book (gender, area, math scale).
  * A year with no household / mother file reads them from the child file.
  * District: whichever route the year has; names normalized, "... URBAN" samples
    flagged as Urban, spellings unified with config/district_aliases.csv.

Safety
  * All quality gates run BEFORE anything is written. One failing gate = nothing written.
  * Silver and fact tables overwrite only the processed years (dynamic partitions).

Run (from the project folder):
  spark-submit spark/6_silver_gold.py                                   # all years
  spark-submit --master spark://localhost:7077 spark/6_silver_gold.py --years 2025
"""
import argparse
import csv
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # make `pipeline` importable

from pyspark.sql import DataFrame, SparkSession, Window  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402

from pipeline.logs import get_logger  # noqa: E402
from pipeline.schema import load_config, normalize_district_name, parse_years  # noqa: E402

log = get_logger("silver_gold")
NULL_TOKENS = ["", "nan", "none", "null", "na", "n/a", "<na>", "-", "."]
FACILITY_COLS = ["electricity", "toilet", "mobile", "tv", "computer", "house_owned"]
PRE_PRIMARY = ["KACHI", "PAKKI", "KG", "PG", "NURSERY", "PREP", "ECE", "PLAYGROUP", "PLAY GROUP",
               "LKG", "UKG", "0"]
SCOPE_REASONS = ["age_out_of_scope", "age_missing_or_invalid", "area_out_of_scope"]


# =============================================================================
# Generic helpers
# =============================================================================
def lake_uri(path: str) -> str:
    """Absolute URI so every worker of a cluster resolves the same folder."""
    if "://" in path or path.startswith(("/Volumes", "/dbfs", "/lakehouse")):
        return path.rstrip("/")
    return Path(path).resolve().as_uri()


def path_exists(spark, path: str) -> bool:
    jpath = spark._jvm.org.apache.hadoop.fs.Path(path)
    return jpath.getFileSystem(spark._jsc.hadoopConfiguration()).exists(jpath)


def clean(col):
    s = F.trim(col.cast("string"))
    return F.when(s.isNull() | F.lower(s).isin(NULL_TOKENS), F.lit(None)).otherwise(s)


def by_year(st: dict, key: str):
    """Per-year code books from settings.values_by_year (only years that define `key`)."""
    for y, ov in (st.get("values_by_year") or {}).items():
        if ov and key in ov:
            yield int(y), ov


def year_setting(st: dict, key: str):
    """A setting that may differ per year (e.g. math_top_level) as a Spark column."""
    expr = F.lit(st[key])
    for y, ov in by_year(st, key):
        expr = F.when(F.col("year") == y, F.lit(ov[key])).otherwise(expr)
    return expr


def label_map(mapping: dict):
    return F.create_map(*[x for k, v in mapping.items() for x in (F.lit(str(k)), F.lit(v))])


def typed(col, spec: dict, st: dict):
    """Turn cleaned text into the canonical type. Unparseable values become NULL."""
    t, s = spec["type"], clean(col)
    if t == "string":
        if spec.get("labels"):  # e.g. institution 1 -> Government
            key = F.regexp_replace(s, r"\.0+$", "")
            return F.coalesce(F.element_at(label_map(st[spec["labels"]]), key), s)
        return s
    if t == "id":
        return F.regexp_replace(s, r"\.0+$", "")          # 12345.0 -> 12345 (Excel float ids)
    if t == "int":
        v = s.cast("double").cast("int")
        return F.when(v >= spec["valid_min"], v) if "valid_min" in spec else v
    if t == "float":
        return s.cast("double")
    if t == "flag":
        def flag(yes, no):
            low, num = F.lower(s), s.cast("double")
            yes, no = [str(v).lower() for v in yes], [str(v).lower() for v in no]
            return (F.when(low.isin(yes), 1).when(low.isin(no), 0)
                     .when(F.abs(num) == 1, 1).when(num == 0, 0)    # 1 / -1 (Access) / 0
                     .otherwise(F.lit(None)).cast("int"))
        expr = flag(spec.get("true_values", st["true_values"]), spec.get("false_values", st["false_values"]))
        for y, ov in by_year(st, "true_values"):
            expr = F.when(F.col("year") == y, flag(ov["true_values"], ov.get("false_values", []))).otherwise(expr)
        return expr
    if t == "gender":
        def gender(gv):
            low = F.lower(s)
            return (F.when(low.isin([str(v).lower() for v in gv["F"]]), "F")
                     .when(low.isin([str(v).lower() for v in gv["M"]]), "M")
                     .when(s.isNull(), F.lit(None)).otherwise("U"))
        expr = gender(st["gender_values"])
        for y, ov in by_year(st, "gender_values"):
            expr = F.when(F.col("year") == y, gender(ov["gender_values"])).otherwise(expr)
        return expr
    if t == "area":
        def area(av):
            low = F.lower(s)
            return (F.when(low.isin([str(v).lower() for v in av["Rural"]]), "Rural")
                     .when(low.isin([str(v).lower() for v in av["Urban"]]), "Urban")
                     .when(s.isNull(), F.lit(None)).otherwise("Other"))
        expr = area(st["area_values"])
        for y, ov in by_year(st, "area_values"):
            expr = F.when(F.col("year") == y, area(ov["area_values"])).otherwise(expr)
        return expr
    raise ValueError(t)


def alias_parts(alias: str) -> list[str]:
    return re.split(r"[+|]", alias)


def alias_expr(alias: str):
    """'col'  |  composite key 'psu+hhid' -> 'P_H'  |  one-hot 'lvl1|lvl2|lvl3' -> highest level set."""
    if "|" in alias:
        parts = alias.split("|")
        hits = [F.when(clean(F.col(p)).isNotNull() & (clean(F.col(p)) != "0"), F.lit(i + 1))
                for i, p in enumerate(parts)]
        return F.greatest(*hits).cast("string")
    parts = alias.split("+")
    if len(parts) == 1:
        return clean(F.col(alias))
    cols = [F.regexp_replace(clean(F.col(p)), r"\.0+$", "") for p in parts]
    all_present = cols[0].isNotNull()
    for c in cols[1:]:
        all_present = all_present & c.isNotNull()
    return F.when(all_present, F.concat_ws("_", *cols))


def conform(df: DataFrame, table_cfg: dict, st: dict, keep=("_source_file", "_row_number")) -> DataFrame:
    """Bronze -> canonical columns. Missing aliases => NULL column, never an error."""
    present = set(df.columns)
    exprs = [F.col("year").cast("int").alias("year")]
    exprs += [F.col(k) for k in keep if k in present]
    for canon, spec in table_cfg["columns"].items():
        hits = [a for a in spec["aliases"] if all(p in present for p in alias_parts(a))]
        raw = F.coalesce(*[alias_expr(a) for a in hits]) if hits else F.lit(None).cast("string")
        for y, alias in (spec.get("by_year") or {}).items():   # year_overrides win for that year
            ok = all(p in present for p in alias_parts(alias))
            raw = F.when(F.col("year") == y, alias_expr(alias) if ok else F.lit(None).cast("string")
                         ).otherwise(raw)
        exprs.append(typed(raw, spec, st).alias(canon))
    return df.select(*exprs)


def yes_no(col):
    return F.when(col == 1, "Yes").when(col == 0, "No").otherwise("Unknown")


def band(col, bands, upper_inclusive: bool):
    expr = F.lit(None).cast("string")
    for lo, hi, label in reversed(bands):
        cond = col >= lo
        if hi is not None:
            cond = cond & ((col <= hi) if upper_inclusive else (col < hi))
        expr = F.when(cond, F.lit(label)).otherwise(expr)
    return expr


def null_cols(df: DataFrame, names, dtype="string") -> DataFrame:
    for n in names:
        df = df.withColumn(n, F.lit(None).cast(dtype))
    return df


def union_all(parts):
    out = parts[0]
    for p in parts[1:]:
        out = out.unionByName(p)
    return out


# =============================================================================
# Place names: one key per district / province across all years
# =============================================================================
def norm_name(col):
    """Same rule as pipeline.schema.normalize_district_name."""
    s = F.regexp_replace(F.upper(col), r"[^A-Z0-9 ]", " ")
    s = F.trim(F.regexp_replace(s, r"\s+", " "))
    return F.when(s == "", F.lit(None)).otherwise(s)


def strip_urban(col):
    s = F.trim(F.regexp_replace(col, r"\s*\bURBAN$", ""))
    return F.when(s == "", F.lit(None)).otherwise(s)


def read_pairs(path: Path, a: str, b: str) -> list[tuple[str, str]]:
    if not Path(path).exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    out = []
    for r in rows:
        x, y = normalize_district_name(r.get(a)), normalize_district_name(r.get(b))
        if x and y:
            out.append((x, y))
    return out


class Places:
    """Normalize -> drop ' URBAN' -> spelling aliases, for districts and provinces."""

    def __init__(self, spark, district_aliases: Path, province_aliases: Path, parents: Path):
        def small(pairs, a, b):
            return spark.createDataFrame(pairs, f"{a} STRING, {b} STRING") if pairs else None
        self.district = small(read_pairs(district_aliases, "variant", "canonical"), "variant", "canonical")
        self.province = small(read_pairs(province_aliases, "variant", "canonical"), "variant", "canonical")
        self.parents = small(read_pairs(parents, "district", "parent_district"), "district_key", "parent_district")

    @staticmethod
    def _apply(df, src, aliases, out):
        if aliases is None:
            return df.withColumn(out, F.col(src))
        a = aliases.withColumnRenamed("variant", src)
        return (df.join(F.broadcast(a), src, "left")
                  .withColumn(out, F.coalesce("canonical", src)).drop("canonical"))

    def key(self, df, raw_col: str, out: str, kind: str):
        tmp = f"_{out}_norm"
        df = df.withColumn(tmp, strip_urban(norm_name(F.col(raw_col))))
        df = self._apply(df, tmp, self.district if kind == "district" else self.province, out)
        return df.drop(tmp)


def is_urban(*cols):
    expr = F.lit(False)
    for c in cols:
        expr = expr | F.coalesce(norm_name(c).contains("URBAN"), F.lit(False))
    return expr


# =============================================================================
# Silver
# =============================================================================
class Bronze:
    def __init__(self, spark, lake, years):
        self.spark, self.lake, self.years = spark, lake, years

    def read(self, table):
        path = f"{self.lake}/bronze/{table}"
        if not path_exists(self.spark, path):
            return None
        df = self.spark.read.option("mergeSchema", "true").parquet(path)
        if self.years:
            df = df.filter(F.col("year").isin(self.years))
        return df


def with_fallback(b: Bronze, bronze_child, cfg, table) -> DataFrame | None:
    """Table rows from its own file; years without that file read it from the child file."""
    tcfg, st = cfg["tables"][table], cfg["settings"]
    own = b.read(table)
    parts = [conform(own, tcfg, st)] if own is not None else []
    if tcfg.get("fallback_source") == "child":
        from_child = conform(bronze_child, tcfg, st)
        if own is not None:
            from_child = from_child.join(own.select("year").distinct(), "year", "left_anti")
        parts.append(from_child)
    return union_all(parts) if parts else None


def build_child(bronze_child, cfg) -> DataFrame:
    st = cfg["settings"]
    c = conform(bronze_child, cfg["tables"]["child"], st)

    # Enrollment: three flags (2012) or one status code (2013+, 1 never / 2 dropout / 3 enrolled)
    fn, fd, fe = F.col("flag_never"), F.col("flag_dropped"), F.col("flag_enrolled")
    any_flag = fn.isNotNull() | fd.isNotNull() | fe.isNotNull()
    n_set = F.coalesce(fn, F.lit(0)) + F.coalesce(fd, F.lit(0)) + F.coalesce(fe, F.lit(0))
    code = F.regexp_replace(F.lower(F.col("status_code")), r"\.0+$", "")

    def decode(values):
        sv = {k: [str(v).lower() for v in vals] for k, vals in values.items()}
        return (F.when(code.isin(sv["enrolled"]), "enrolled")
                 .when(code.isin(sv["never_enrolled"]), "never_enrolled")
                 .when(code.isin(sv["dropped_out"]), "dropped_out"))
    from_code = decode(st["status_values"])
    for y, ov in by_year(st, "status_values"):
        from_code = F.when(F.col("year") == y, decode(ov["status_values"])).otherwise(from_code)
    status = (F.when(any_flag & (n_set == 1),
                     F.when(fe == 1, "enrolled").when(fn == 1, "never_enrolled").otherwise("dropped_out"))
               .when(any_flag & (n_set > 1), "CONFLICT")
               .otherwise(from_code))
    c = c.withColumn("enrollment_status", status)

    dup_rank = F.row_number().over(Window.partitionBy("year", "child_id").orderBy("_source_file", "_row_number"))
    c = c.withColumn("_dup_rank", F.when(F.col("child_id").isNotNull(), dup_rank))

    in_scope = [str(v).lower() for v in (st.get("area_values_in_scope") or [])]
    area_out = (F.lit(False) if not in_scope else
                F.col("area").isNotNull() & ~F.lower(F.col("area")).isin(in_scope))
    reason = (F.when(F.col("child_id").isNull(), "missing_child_id")
               .when(F.col("age").isNull(), "age_missing_or_invalid")
               .when((F.col("age") < st["age_min"]) | (F.col("age") > st["age_max"]), "age_out_of_scope")
               .when(area_out, "area_out_of_scope")
               .when(F.col("enrollment_status").isNull(), "no_enrollment_status")
               .when(F.col("enrollment_status") == "CONFLICT", "conflicting_flags")
               .when(F.col("_dup_rank") > 1, "duplicate_child_id"))
    return c.withColumn("reject_reason", reason).drop("_dup_rank")


def build_household(b: Bronze, bronze_child, cfg) -> DataFrame:
    hh = with_fallback(b, bronze_child, cfg, "household")
    if hh is None:
        sys.exit("No household data: no household file and no fallback_source configured.")
    first = Window.partitionBy("year", "household_id").orderBy("_source_file", "_row_number")
    hh = (hh.filter(F.col("household_id").isNotNull())
            .withColumn("_rn", F.row_number().over(first)).filter("_rn = 1").drop("_rn"))

    m = with_fallback(b, bronze_child, cfg, "mother")
    if m is not None:  # one row per household (a household may list several parents)
        m = (m.filter(F.col("household_id").isNotNull()).groupBy("year", "household_id")
              .agg(F.max("mother_went_to_school").alias("mother_went_to_school"),
                   F.first("mother_education", ignorenulls=True).alias("mother_education"),
                   F.first("mother_age", ignorenulls=True).alias("mother_age")))
        hh = hh.join(m, ["year", "household_id"], "left")
    else:
        hh = null_cols(hh, ["mother_went_to_school", "mother_age"], "int")
        hh = null_cols(hh, ["mother_education"])
    return hh


def lookup(b: Bronze, cfg, table, key, cols):
    """Deduplicated lookup table (year, key, cols...) or None if the table never exists."""
    src = b.read(table)
    if src is None:
        return None
    df = conform(src, cfg["tables"][table], cfg["settings"]).filter(F.col(key).isNotNull())
    return df.select("year", key, *cols).dropDuplicates(["year", key])


def resolve_district(hh: DataFrame, b: Bronze, cfg, places: Places) -> DataFrame:
    """Try every available route; first non-null district name wins."""
    vs = lookup(b, cfg, "village_survey", "village_survey_id", ["village_id"])
    vil = lookup(b, cfg, "village", "village_id", ["district_id", "district_name", "province_name"])
    dist = lookup(b, cfg, "district", "district_id", ["district_name", "province_id", "province_name"])
    prov = lookup(b, cfg, "province", "province_id", ["province_name"])

    h = hh
    if vs is not None:
        h = h.join(vs.withColumnRenamed("village_id", "vs_village_id"), ["year", "village_survey_id"], "left")
    else:
        h = null_cols(h, ["vs_village_id"])
    h = h.withColumn("r_village_id", F.coalesce("village_id", "vs_village_id"))

    if vil is not None:
        h = h.join(vil.select("year", F.col("village_id").alias("r_village_id"),
                              F.col("district_id").alias("v_district_id"),
                              F.col("district_name").alias("v_district_name"),
                              F.col("province_name").alias("v_province_name")),
                   ["year", "r_village_id"], "left")
    else:
        h = null_cols(h, ["v_district_id", "v_district_name", "v_province_name"])
    h = h.withColumn("r_district_id", F.coalesce("district_id", "v_district_id"))

    if dist is not None:
        h = h.join(dist.select("year", F.col("district_id").alias("r_district_id"),
                               F.col("district_name").alias("d_district_name"),
                               F.col("province_id").alias("r_province_id"),
                               F.col("province_name").alias("d_province_name")),
                   ["year", "r_district_id"], "left")
    else:
        h = null_cols(h, ["d_district_name", "r_province_id", "d_province_name"])

    if prov is not None:
        h = h.join(prov.select("year", F.col("province_id").alias("r_province_id"),
                               F.col("province_name").alias("p_province_name")),
                   ["year", "r_province_id"], "left")
    else:
        h = null_cols(h, ["p_province_name"])

    h = (h.withColumn("_raw_district", F.coalesce("d_district_name", "district_name", "v_district_name"))
          .withColumn("_raw_province", F.coalesce("p_province_name", "d_province_name", "v_province_name",
                                                  "province_name"))
          .withColumn("name_urban", is_urban(F.col("_raw_district"), F.col("_raw_province"))))
    h = places.key(h, "_raw_district", "district_key", "district")
    h = places.key(h, "_raw_province", "province_key", "province")
    drop = ["vs_village_id", "v_district_id", "v_district_name", "v_province_name", "r_district_id",
            "d_district_name", "r_province_id", "d_province_name", "p_province_name", "_raw_district",
            "_raw_province", "district_name", "province_name"]
    return h.drop(*drop).withColumnRenamed("r_village_id", "village_key_id")


# =============================================================================
# Gold
# =============================================================================
def class_label(col):
    s = F.upper(F.trim(col))
    num = F.regexp_replace(s, r"^0+(?=\d)", "")
    return (F.when(s.isNull(), F.lit(None))
             .when(s.isin(PRE_PRIMARY), "Pre-primary")
             .when(num.rlike(r"^([1-9]|1[0-2])$"), num)
             .otherwise("Other"))


def mother_band(edu, went):
    e = F.upper(F.trim(edu))
    n = e.cast("double")
    higher = r"\b(FA|FSC|ICOM|INTER\w*|BA|BSC|BCOM|GRAD\w*|BACH\w*|MA|MSC|MASTER\w*|MPHIL|PHD|PROF\w*|DIPLOMA)\b"
    return (F.when(went == 0, "None")
             .when(n.isNotNull() & (n <= 0), "None")
             .when(n.between(1, 5), "Primary (1-5)")
             .when(n.between(6, 8), "Middle (6-8)")
             .when(n.between(9, 10), "Matric (9-10)")
             .when(n >= 11, "Higher (11+)")
             .when(e.rlike(r"PRIMARY|ECE"), "Primary (1-5)")
             .when(e.rlike(r"MIDDLE"), "Middle (6-8)")
             .when(e.rlike(r"MATRIC|SSC"), "Matric (9-10)")
             .when(e.rlike(higher), "Higher (11+)")
             .when(went == 1, "Schooled, level unknown")
             .otherwise("Unknown"))


def build_fact_child(child_clean, hh, cfg, places: Places) -> DataFrame:
    st = cfg["settings"]
    h = hh.select("year", "household_id", F.lit(1).alias("household_matched"),
                  F.col("district_key").alias("hh_district_key"), F.col("province_key").alias("hh_province_key"),
                  F.col("area").alias("hh_area"), F.col("name_urban").alias("hh_name_urban"),
                  *FACILITY_COLS, "house_type", "school_distance",
                  "mother_went_to_school", "mother_education")
    f = child_clean.join(h, ["year", "household_id"], "left")
    f = places.key(f, "district_name", "child_district_key", "district")
    f = places.key(f, "province_name", "child_province_key", "province")
    f = f.withColumn("child_name_urban", is_urban(F.col("district_name"), F.col("province_name")))

    status = F.col("enrollment_status")
    math_top = year_setting(st, "math_top_level")
    rl, ml, el = F.col("reading_level"), F.col("math_level"), F.col("english_level")

    def reached(level, top):
        return F.when(level.isNull(), F.lit(None)).when(level >= top, 1).otherwise(0)

    return f.select(
        "year",
        F.concat_ws("_", F.col("year").cast("string"), "child_id").alias("child_key"),
        "child_id",
        F.concat_ws("_", F.col("year").cast("string"), "household_id").alias("household_key"),
        "household_id",
        F.coalesce("household_matched", F.lit(0)).alias("household_matched"),
        F.coalesce("hh_district_key", "child_district_key", F.lit("UNRESOLVED")).alias("district_key"),
        F.coalesce("hh_province_key", "child_province_key", F.lit("UNKNOWN")).alias("province_name"),
        F.coalesce("area", "hh_area",
                   F.when(F.coalesce("hh_name_urban", F.lit(False)) | F.col("child_name_urban"), F.lit("Urban")),
                   F.lit(st["default_area_when_missing"])).alias("area"),
        "age", band(F.col("age"), st["age_bands"], True).alias("age_band"),
        F.coalesce("gender", F.lit("U")).alias("gender"),
        status.alias("enrollment_status"),
        F.when(status == "enrolled", 0).otherwise(1).alias("oosc_flag"),
        F.when(status == "never_enrolled", 1).otherwise(0).alias("never_enrolled_flag"),
        F.when(status == "dropped_out", 1).otherwise(0).alias("dropped_out_flag"),
        F.when(status == "enrolled", F.coalesce("institution", F.lit("Unknown")))
         .otherwise("Not enrolled").alias("institution_type"),
        F.when(status == "enrolled", class_label(F.col("class_grade"))).alias("class_grade"),
        # learning (ASER tools: reading/english 1..5, maths 1..top where top = division)
        rl.alias("reading_level"), ml.alias("math_level"), el.alias("english_level"),
        F.when(rl.isNotNull() | ml.isNotNull() | el.isNotNull(), 1).otherwise(0).alias("assessed_flag"),
        reached(rl, F.lit(5)).alias("can_read_story"),
        reached(ml, math_top).alias("can_do_division"),
        reached(el, F.lit(5)).alias("can_read_english_sentence"),
        *[yes_no(F.col(c)).alias(c) for c in FACILITY_COLS],
        F.coalesce("house_type", F.lit("Unknown")).alias("house_type"),
        F.coalesce(band(F.col("school_distance"), st["distance_bands"], False), F.lit("Unknown"))
         .alias("school_distance_band"),
        yes_no(F.col("mother_went_to_school")).alias("mother_went_to_school"),
        mother_band(F.col("mother_education"), F.col("mother_went_to_school")).alias("mother_education_band"),
    )


def build_fact_household(fact_child: DataFrame) -> DataFrame:
    attrs = ["district_key", "province_name", "area", *FACILITY_COLS, "house_type", "school_distance_band",
             "mother_went_to_school", "mother_education_band"]
    return (fact_child.groupBy("year", "household_key", "household_id")
            .agg(*[F.first(a).alias(a) for a in attrs],
                 F.count("*").alias("children_5_16"),
                 F.sum("oosc_flag").alias("oosc_children"))
            .withColumn("any_child_oosc", F.when(F.col("oosc_children") > 0, 1).otherwise(0)))


def wilson(p, n, z=1.96):
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * F.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return centre - half, centre + half


def rate(num, den, digits=4):
    return F.round(F.col(num) / F.when(F.col(den) > 0, F.col(den)), digits)


def build_kpi_district_year(fact: DataFrame, min_n: int) -> DataFrame:
    is_f, is_m = F.col("gender") == "F", F.col("gender") == "M"
    class5 = (F.col("class_grade") == "5") & F.col("can_read_story").isNotNull()
    g = fact.groupBy("year", "district_key", "area").agg(
        F.count("*").alias("children"),
        F.sum("oosc_flag").alias("oosc"),
        F.sum("never_enrolled_flag").alias("never_enrolled"),
        F.sum("dropped_out_flag").alias("dropped_out"),
        F.sum(F.when(is_f, 1).otherwise(0)).alias("girls"),
        F.sum(F.when(is_f, F.col("oosc_flag")).otherwise(0)).alias("girls_oosc"),
        F.sum(F.when(is_m, 1).otherwise(0)).alias("boys"),
        F.sum(F.when(is_m, F.col("oosc_flag")).otherwise(0)).alias("boys_oosc"),
        F.count("can_read_story").alias("assessed_reading"),
        F.sum("can_read_story").alias("can_read_story"),
        F.count("can_do_division").alias("assessed_math"),
        F.sum("can_do_division").alias("can_do_division"),
        F.sum(F.when(class5, 1).otherwise(0)).alias("class5_assessed"),
        F.sum(F.when(class5, F.col("can_read_story")).otherwise(0)).alias("class5_can_read_story"))
    r = F.col("oosc") / F.col("children")
    lo, hi = wilson(r, F.col("children"))
    g = (g.withColumn("oosc_rate", F.round(r, 4))
          .withColumn("oosc_rate_ci_low", F.round(lo, 4))
          .withColumn("oosc_rate_ci_high", F.round(hi, 4))
          .withColumn("girls_oosc_rate", rate("girls_oosc", "girls"))
          .withColumn("boys_oosc_rate", rate("boys_oosc", "boys"))
          .withColumn("gender_gap_pp", F.round((F.col("girls_oosc_rate") - F.col("boys_oosc_rate")) * 100, 2))
          .withColumn("never_enrolled_share_of_oosc", rate("never_enrolled", "oosc"))
          .withColumn("story_rate", rate("can_read_story", "assessed_reading"))
          .withColumn("division_rate", rate("can_do_division", "assessed_math"))
          .withColumn("class5_story_rate", rate("class5_can_read_story", "class5_assessed"))
          .withColumn("small_sample", F.col("children") < min_n))
    by_district = Window.partitionBy("district_key", "area").orderBy("year")
    g = (g.withColumn("prev_year", F.lag("year").over(by_district))
          .withColumn("prev_oosc_rate", F.lag("oosc_rate").over(by_district))
          .withColumn("prev_girls_oosc_rate", F.lag("girls_oosc_rate").over(by_district))
          .withColumn("change_pp_vs_prev", F.round((F.col("oosc_rate") - F.col("prev_oosc_rate")) * 100, 2)))
    pr = F.percent_rank().over(Window.partitionBy("year", "area").orderBy("oosc_rate"))
    g = g.withColumn("_pr", pr).withColumn(
        "risk_tier", F.when(F.col("_pr") <= 0.33, "Low").when(F.col("_pr") <= 0.66, "Medium").otherwise("High"))
    rank = F.dense_rank().over(Window.partitionBy("year", "area").orderBy(F.desc("oosc_rate")))
    return g.withColumn("rank_in_year", rank).drop("_pr")


def build_district_priority(kpi_d: DataFrame, st: dict) -> DataFrame:
    """One row per district: recent level (two latest surveys pooled), progress, learning,
    percentile scores and a weighted priority score. Rules live in settings.priority."""
    p = st["priority"]
    k = kpi_d.filter((F.col("area") == p["area"]) & (F.col("children") >= p["min_children_per_survey"]))
    newest = Window.partitionBy("district_key").orderBy(F.desc("year"))
    oldest = Window.partitionBy("district_key").orderBy("year")
    k = (k.withColumn("_rd", F.row_number().over(newest)).withColumn("_ra", F.row_number().over(oldest))
          .withColumn("_surveys", F.count("*").over(Window.partitionBy("district_key"))))
    sums = [F.sum(c).alias(c) for c in ("children", "oosc", "girls", "girls_oosc", "boys", "boys_oosc")]

    recent = (k.filter(F.col("_rd") <= p["pool_surveys"]).groupBy("district_key")
               .agg(*sums, F.max("year").alias("latest_year"), F.min("year").alias("recent_from_year"),
                    F.max("_surveys").alias("surveys_available")))
    early = (k.filter(F.col("_ra") <= p["pool_surveys"]).groupBy("district_key")
              .agg((F.sum("oosc") / F.sum("children")).alias("early_oosc_rate"),
                   F.min("year").alias("first_year")))
    latest_row = (k.filter(F.col("_rd") == 1)
                   .select("district_key", "girls_oosc_rate", "prev_girls_oosc_rate"))
    learn = (kpi_d.filter((F.col("area") == p["area"]) & ~F.col("year").isin(p["learning_exclude_years"])
                          & (F.col("class5_assessed") >= p["min_class5_assessed"]))
              .withColumn("_rn", F.row_number().over(newest)).filter("_rn = 1")
              .select("district_key", F.col("year").alias("learning_year"),
                      F.round(1 - F.col("class5_story_rate"), 4).alias("learning_poverty")))

    r = F.col("oosc") / F.col("children")
    lo, hi = wilson(r, F.col("children"))
    d = (recent.filter(F.col("children") >= p["min_children"])
         .join(early, "district_key", "left").join(latest_row, "district_key", "left")
         .join(learn, "district_key", "left")
         .withColumn("oosc_rate", F.round(r, 4))
         .withColumn("oosc_rate_ci_low", F.round(lo, 4)).withColumn("oosc_rate_ci_high", F.round(hi, 4))
         .withColumn("girls_rate_recent", rate("girls_oosc", "girls"))
         .withColumn("boys_rate_recent", rate("boys_oosc", "boys"))
         .withColumn("gender_gap_pp", F.round((F.col("girls_rate_recent") - F.col("boys_rate_recent")) * 100, 2))
         # progress only when the early and recent pools do not overlap
         .withColumn("change_pp", F.when(F.col("surveys_available") >= 2 * p["pool_surveys"],
                                         F.round((F.col("oosc_rate") - F.col("early_oosc_rate")) * 100, 2))))

    everyone = Window.partitionBy(F.lit(1))
    weights = p["weights"]
    for m in weights:  # percentile among districts that have the indicator; missing -> neutral 0.5
        rk = F.rank().over(Window.partitionBy(F.lit(1)).orderBy(F.col(m).asc_nulls_last()))
        n = F.count(m).over(everyone)
        d = d.withColumn(f"score_{m}", F.round(
            F.when(F.col(m).isNull(), 0.5).when(n > 1, (rk - 1) / (n - 1)).otherwise(0.5), 4))
    total_w = sum(weights.values())
    d = d.withColumn("priority_score", F.round(
        sum(F.col(f"score_{m}") * w for m, w in weights.items()) / total_w * 100, 1))
    contrib = {m: F.col(f"score_{m}") * w for m, w in weights.items()}
    driver = F.lit(None).cast("string")
    for m in weights:  # the component contributing most explains "why"
        cond = F.lit(True)
        for o in weights:
            if o != m:
                cond = cond & (contrib[m] >= contrib[o])
        driver = F.when(cond & driver.isNull(), F.lit(m)).otherwise(driver)
    labels = {"oosc_rate": "High out-of-school rate", "gender_gap_pp": "Large gender gap",
              "learning_poverty": "Low learning", "change_pp": "Worsening / slow progress"}
    d = d.withColumn("main_driver", F.element_at(label_map(labels), driver))
    jump = F.abs(F.col("girls_oosc_rate") - F.col("prev_girls_oosc_rate")) * 100
    d = d.withColumn("data_check", F.when(jump > p["volatility_flag_pp"], F.lit(
        "Latest survey moved sharply for girls - verify before acting")).otherwise(F.lit("OK")))
    rank_w = Window.partitionBy(F.lit(1)).orderBy(F.desc("priority_score"), F.desc("oosc_rate"))
    d = d.withColumn("priority_rank", F.row_number().over(rank_w)).withColumn(
        "priority_tier", F.when(F.col("priority_rank") <= p["priority_1"], "Priority 1")
                          .when(F.col("priority_rank") <= p["priority_1"] + p["priority_2"], "Priority 2")
                          .otherwise("Monitor"))
    keep = ["district_key", "priority_rank", "priority_tier", "priority_score", "main_driver", "data_check",
            "recent_from_year", "latest_year", "surveys_available", "children", "oosc", "oosc_rate",
            "oosc_rate_ci_low", "oosc_rate_ci_high", "girls_rate_recent", "boys_rate_recent", "gender_gap_pp",
            "first_year", "early_oosc_rate", "change_pp", "learning_year", "learning_poverty",
            *[f"score_{m}" for m in weights]]
    return d.select(*keep)


FACTORS = ["gender", "age_band", "province_name", "area", *FACILITY_COLS, "house_type",
           "school_distance_band", "mother_went_to_school", "mother_education_band"]


def build_kpi_factor_year(fact: DataFrame) -> DataFrame:
    """Long table: OOSC rate for every level of every factor, by year and area."""
    parts = [fact.groupBy("year", F.col("area").alias("area_scope"), F.lit(f).alias("factor"),
                          F.coalesce(F.col(f).cast("string"), F.lit("Unknown")).alias("level"))
             .agg(F.count("*").alias("children"), F.sum("oosc_flag").alias("oosc"),
                  F.sum("never_enrolled_flag").alias("never_enrolled"),
                  F.sum("dropped_out_flag").alias("dropped_out"))
             for f in FACTORS]
    out = union_all(parts)
    tot = Window.partitionBy("year", "area_scope", "factor")
    return (out.withColumn("oosc_rate", F.round(F.col("oosc") / F.col("children"), 4))
               .withColumn("share_of_children", F.round(F.col("children") / F.sum("children").over(tot), 4)))


def build_kpi_learning_year(fact: DataFrame) -> DataFrame:
    """Learning outcomes by year, area, province, gender, school type and age band."""
    return (fact.filter(F.col("assessed_flag") == 1)
            .groupBy("year", "area", "province_name", "gender", "institution_type", "age_band")
            .agg(F.count("*").alias("assessed"),
                 F.count("can_read_story").alias("assessed_reading"), F.sum("can_read_story").alias("can_read_story"),
                 F.count("can_do_division").alias("assessed_math"), F.sum("can_do_division").alias("can_do_division"),
                 F.count("can_read_english_sentence").alias("assessed_english"),
                 F.sum("can_read_english_sentence").alias("can_read_english_sentence"))
            .withColumn("story_rate", rate("can_read_story", "assessed_reading"))
            .withColumn("division_rate", rate("can_do_division", "assessed_math"))
            .withColumn("english_rate", rate("can_read_english_sentence", "assessed_english")))


def build_school_supply(b: Bronze, cfg, places: Places) -> DataFrame | None:
    vs = lookup(b, cfg, "village_survey", "village_survey_id", ["village_id"])
    vil = lookup(b, cfg, "village", "village_id", ["district_id", "district_name"])
    dist = lookup(b, cfg, "district", "district_id", ["district_name"])
    parts = []
    for t, label in (("gov_school", "Government"), ("pvt_school", "Private")):
        src = b.read(t)
        if src is None:
            continue
        s = conform(src, cfg["tables"][t], cfg["settings"]).withColumn("school_type", F.lit(label))
        if vs is not None:  # 2012-2014: schools carry the village *survey* id
            s = s.join(vs.withColumnRenamed("village_id", "vs_vid"), ["year", "village_survey_id"], "left")
            s = s.withColumn("village_id", F.coalesce("village_id", "vs_vid"))
        if vil is not None:
            s = s.join(vil.select("year", "village_id", F.col("district_id").alias("v_did"),
                                  F.col("district_name").alias("v_dn")), ["year", "village_id"], "left")
        else:
            s = null_cols(s, ["v_did", "v_dn"])
        s = s.withColumn("r_did", F.coalesce("district_id", "v_did"))
        if dist is not None:
            s = s.join(dist.select("year", F.col("district_id").alias("r_did"),
                                   F.col("district_name").alias("d_dn")), ["year", "r_did"], "left")
        else:
            s = null_cols(s, ["d_dn"])
        s = s.withColumn("_dn", F.coalesce("d_dn", "district_name", "v_dn"))
        s = places.key(s, "_dn", "district_key", "district")
        parts.append(s.select("year", F.coalesce("district_key", F.lit("UNRESOLVED")).alias("district_key"),
                              "school_type"))
    if not parts:
        return None
    g = union_all(parts).groupBy("year", "district_key").agg(
        F.sum(F.when(F.col("school_type") == "Government", 1).otherwise(0)).alias("gov_schools_surveyed"),
        F.sum(F.when(F.col("school_type") == "Private", 1).otherwise(0)).alias("pvt_schools_surveyed"))
    return g.withColumn("private_share", F.round(
        F.col("pvt_schools_surveyed") / (F.col("pvt_schools_surveyed") + F.col("gov_schools_surveyed")), 4))


def build_dims(fact_all: DataFrame, cfg, spark, places: Places):
    latest = Window.partitionBy("district_key").orderBy(F.desc("year"))
    prov = (fact_all.filter(F.col("province_name") != "UNKNOWN")
            .select("district_key", "year", "province_name").distinct()
            .withColumn("_r", F.row_number().over(latest)).filter("_r = 1")
            .select("district_key", "province_name"))
    years_per = fact_all.groupBy("district_key").agg(
        F.min("year").alias("first_year"), F.max("year").alias("last_year"),
        F.countDistinct("year").alias("years_present"))
    dim_district = (years_per.join(prov, "district_key", "left")
                    .withColumn("district_name", F.initcap(F.lower("district_key")))
                    .withColumn("province_name", F.initcap(F.lower(F.coalesce("province_name", F.lit("Unknown")))))
                    .withColumn("country", F.lit("Pakistan")))
    if places.parents is not None:
        dim_district = dim_district.join(F.broadcast(places.parents), "district_key", "left")
    else:
        dim_district = null_cols(dim_district, ["parent_district"])
    dim_district = dim_district.withColumn(
        "parent_district", F.initcap(F.lower(F.coalesce("parent_district", "district_key"))))
    n_years = fact_all.select("year").distinct().count()
    dim_district = dim_district.withColumn("in_every_year", F.col("years_present") == n_years)
    dim_year = fact_all.groupBy("year").agg(F.countDistinct("district_key").alias("districts_covered")) \
                       .withColumn("year_label", F.col("year").cast("string"))
    st = cfg["settings"]
    rows = []
    for order, (lo, hi, label) in enumerate(st["age_bands"], start=1):
        rows += [(a, label, order) for a in range(lo, hi + 1)]
    dim_age = spark.createDataFrame(rows, "age INT, age_band STRING, age_band_order INT")
    return dim_district, dim_year, dim_age


# =============================================================================
# Quality gates
# =============================================================================
def run_gates(bronze_child, child_all, fact, kpi_children_by_year, st):
    raw = dict(bronze_child.groupBy("year").count().collect())
    stats = {r["year"]: r for r in child_all.groupBy("year").agg(
        F.sum(F.when(F.col("reject_reason").isNull(), 1).otherwise(0)).alias("clean"),
        F.sum(F.when(F.col("reject_reason").isNotNull(), 1).otherwise(0)).alias("rejected"),
        F.sum(F.when(F.col("reject_reason").isNotNull() & ~F.col("reject_reason").isin(SCOPE_REASONS), 1)
               .otherwise(0)).alias("quality_rejected")).collect()}
    fstats = {r["year"]: r for r in fact.groupBy("year").agg(
        F.count("*").alias("fact"), F.countDistinct("child_key").alias("unique_keys"),
        F.sum(F.when(F.col("district_key") == "UNRESOLVED", 1).otherwise(0)).alias("unresolved"),
        F.sum("household_matched").alias("hh_matched")).collect()}

    results = []
    for y in sorted(raw):
        s, fs = stats.get(y), fstats.get(y)
        clean_n = s["clean"] if s else 0
        rej = s["rejected"] if s else 0
        qrej = s["quality_rejected"] if s else 0
        fact_n = fs["fact"] if fs else 0
        uniq = fs["unique_keys"] if fs else 0
        unres = fs["unresolved"] if fs else 0
        hh_match = (fs["hh_matched"] or 0) / max(fact_n, 1) if fs else 0
        min_match = st.get("min_household_match_share", 0.95)
        in_scope = max(clean_n + qrej, 1)
        checks = [
            ("G1 clean + rejected = raw", f"{clean_n:,} + {rej:,} = {raw[y]:,}", clean_n + rej == raw[y]),
            ("G2 no child lost/duplicated in joins", f"clean {clean_n:,} vs fact {fact_n:,}", clean_n == fact_n),
            ("G3 child_key unique", f"{uniq:,} unique of {fact_n:,}", uniq == fact_n),
            ("G4 quality rejects within limit",
             f"{qrej:,} = {qrej / in_scope:.2%} (max {st['max_quality_reject_share']:.0%})",
             qrej / in_scope <= st["max_quality_reject_share"]),
            ("G5 districts resolved", f"{unres:,} unresolved = {unres / max(fact_n, 1):.2%} "
             f"(max {st['max_unresolved_district_share']:.0%})",
             unres / max(fact_n, 1) <= st["max_unresolved_district_share"]),
            ("G6 KPI totals = fact", f"{kpi_children_by_year.get(y, 0):,} vs {fact_n:,}",
             kpi_children_by_year.get(y, 0) == fact_n),
            ("G7 year not empty", f"{clean_n:,} clean rows", clean_n > 0),
            ("G8 children linked to a household", f"{hh_match:.2%} (min {min_match:.0%})", hh_match >= min_match),
        ]
        for name, detail, ok in checks:
            results.append((y, name, detail, bool(ok)))
    return results


# =============================================================================
# Main
# =============================================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lake", default=os.getenv("LAKE_DIR", "lake"))
    ap.add_argument("--config", default="config/schema_map.yaml")
    ap.add_argument("--aliases", default="config/district_aliases.csv")
    ap.add_argument("--province-aliases", default="config/province_aliases.csv")
    ap.add_argument("--parents", default="config/district_parents.csv")
    ap.add_argument("--years", nargs="*", help="years to (re)build; default all in bronze")
    args = ap.parse_args()

    cfg = load_config(args.config)
    st = cfg["settings"]
    lake = lake_uri(args.lake)
    years = parse_years(args.years)
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:6]}"

    spark = (SparkSession.builder.appName("aser-silver-gold")
             .config("spark.sql.sources.partitionOverwriteMode", "dynamic")
             .config("spark.sql.ansi.enabled", "false")   # bad text -> NULL instead of a crash (Spark 4 default is ANSI)
             .config("spark.sql.shuffle.partitions", os.getenv("SHUFFLE_PARTITIONS", "16"))
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    log.info("run_id=%s lake=%s years=%s master=%s", run_id, lake, years or "all", spark.sparkContext.master)

    b = Bronze(spark, lake, years)
    bronze_child = b.read("child")
    if bronze_child is None:
        sys.exit(f"No bronze child data in {lake}/bronze/child. Run 5_ingest_bronze.py first.")
    places = Places(spark, Path(args.aliases), Path(args.province_aliases), Path(args.parents))

    # ---- silver -------------------------------------------------------------
    child_all = build_child(bronze_child, cfg).cache()
    child_clean = child_all.filter(F.col("reject_reason").isNull()).drop("reject_reason")
    child_rejected = child_all.filter(F.col("reject_reason").isNotNull())
    hh = resolve_district(build_household(b, bronze_child, cfg), b, cfg, places).cache()

    # ---- gold facts (selected years) ---------------------------------------
    fact = build_fact_child(child_clean, hh, cfg, places).cache()
    kpi_children = dict(fact.groupBy("year").count().collect())  # G6 input from the same fact

    # ---- gates BEFORE writing ----------------------------------------------
    results = run_gates(bronze_child, child_all, fact, kpi_children, st)
    log.info("Quality gates")
    for y, name, detail, ok in results:
        log.info("  %s [%s] %-38s %s", y, "PASS" if ok else "FAIL", name, detail)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    gate_df = spark.createDataFrame([(run_id, now, y, n, d, ok) for y, n, d, ok in results],
                                    "run_id STRING, run_at STRING, year INT, gate STRING, detail STRING, passed BOOLEAN")
    gate_df.coalesce(1).write.mode("append").parquet(f"{lake}/_meta/quality_gates")
    if not all(r[3] for r in results):
        spark.stop()
        sys.exit("Quality gate failed - nothing written to silver/gold. Gate log saved in _meta/quality_gates.")

    # ---- write silver + facts (only the processed years are replaced) ------
    def write_years(df, path):
        df.write.mode("overwrite").partitionBy("year").parquet(f"{lake}/{path}")
        log.info("  wrote %s", path)

    write_years(child_clean, "silver/child")
    write_years(child_rejected, "silver/child_rejected")
    write_years(hh, "silver/household")
    write_years(fact, "gold/fact_child")
    write_years(build_fact_household(fact), "gold/fact_household")

    # ---- dims + KPIs rebuilt over ALL years (so year-on-year change is right) --
    fact_all = spark.read.parquet(f"{lake}/gold/fact_child").cache()
    dim_district, dim_year, dim_age = build_dims(fact_all, cfg, spark, places)
    kpi_d = build_kpi_district_year(fact_all, st["min_reliable_n"])
    full = {"gold/dim_district": dim_district, "gold/dim_year": dim_year, "gold/dim_age": dim_age,
            "gold/kpi_district_year": kpi_d, "gold/kpi_factor_year": build_kpi_factor_year(fact_all),
            "gold/kpi_learning_year": build_kpi_learning_year(fact_all),
            "gold/kpi_district_priority": build_district_priority(kpi_d, st)}
    supply = build_school_supply(Bronze(spark, lake, []), cfg, places)
    if supply is not None:
        full["gold/kpi_school_supply"] = supply
    try:
        rej_all = spark.read.parquet(f"{lake}/silver/child_rejected")
        full["gold/dq_rejections"] = (rej_all.groupBy("year", "reject_reason").count()
                                      .withColumnRenamed("count", "rows"))
    except Exception:  # no rejected rows in any year -> folder has no data files
        log.info("  no rejected rows in any year")
    for path, df in full.items():
        df.coalesce(1).write.mode("overwrite").parquet(f"{lake}/{path}")
        log.info("  wrote %s", path)

    total = fact_all.count()
    kpi_total = kpi_d.agg(F.sum("children")).first()[0]
    if total != kpi_total:  # cross-year reconciliation
        sys.exit(f"Reconciliation failed: fact {total:,} vs kpi {kpi_total:,}")
    log.info("Done. %s children across %s year(s) in gold.", f"{total:,}", dim_year.count())
    spark.stop()


if __name__ == "__main__":
    main()
