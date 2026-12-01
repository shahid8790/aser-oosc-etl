"""Step 10 - Event stream: Spark Structured Streaming over lake/landing/events/.

landing/events/*.json  (append-only, written by 9_generate_events.py or a real app)
  -> bronze/events            every line as received + batch_id     (raw kept)
  -> silver/events            valid events, typed, district_key added
  -> silver/events_rejected   quarantined events + reject_reason
  -> gold/events_district_day provisional live KPIs (district x day)
  -> _meta/stream_batches     per-batch reconciliation: input = valid + rejected

Trustworthy by design
  * Explicit schema; malformed lines are kept (never dropped) and quarantined.
  * Checkpoint (lake/_checkpoints/events) = each file is processed exactly once.
  * Each micro-batch writes partitions named by batch_id with overwrite, so a retried
    batch replaces itself instead of appending twice (idempotent).
  * Duplicates (same event_id re-sent) are rejected against this batch and history.
  * Live events never touch the survey gold tables; they are a separate, provisional feed.

Run:
  spark-submit spark/10_stream_events.py                 # process what has arrived, then stop
  spark-submit spark/10_stream_events.py --continuous    # keep listening (Ctrl+C to stop)
"""
import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pyspark.sql import SparkSession, Window  # noqa: E402
from pyspark.sql import functions as F  # noqa: E402
from pyspark.sql import types as T  # noqa: E402

from pipeline.events import EVENT_FIELDS, RULES  # noqa: E402
from pipeline.logs import get_logger  # noqa: E402
from pipeline.schema import load_district_aliases  # noqa: E402

log = get_logger("stream_events")
SPARK_TYPES = {"STRING": T.StringType(), "INT": T.IntegerType()}


def lake_uri(path: str) -> str:
    if "://" in path or path.startswith(("/Volumes", "/dbfs", "/lakehouse")):
        return path.rstrip("/")
    return Path(path).resolve().as_uri()


def path_exists(spark, path: str) -> bool:
    jpath = spark._jvm.org.apache.hadoop.fs.Path(path)
    return jpath.getFileSystem(spark._jsc.hadoopConfiguration()).exists(jpath)


def event_schema() -> T.StructType:
    fields = [T.StructField(n, SPARK_TYPES[t], True) for n, t in EVENT_FIELDS.items()]
    return T.StructType(fields + [T.StructField("_corrupt_record", T.StringType(), True)])


def district_key(col, alias_map: dict):
    """Same normalization as the batch pipeline (upper, punctuation -> space, aliases)."""
    s = F.trim(F.regexp_replace(F.regexp_replace(F.upper(col), r"[^A-Z0-9 ]", " "), r"\s+", " "))
    s = F.when(s == "", F.lit(None)).otherwise(s)
    if not alias_map:
        return s
    m = F.create_map(*[x for k, v in alias_map.items() for x in (F.lit(k), F.lit(v))])
    return F.coalesce(F.element_at(m, s), s)


def reject_reason():
    expr = F.lit(None).cast("string")
    for name, sql in reversed(RULES):  # first rule in the list wins
        expr = F.when(F.expr(sql), F.lit(name)).otherwise(expr)
    return expr


def make_processor(spark, lake: str, alias_map: dict):
    dim_path = f"{lake}/gold/dim_district"
    known = None
    if path_exists(spark, dim_path):
        known = spark.read.parquet(dim_path).select("district_key").distinct().cache()
        log.info("validating districts against %s (%d districts)", dim_path, known.count())
    else:
        log.warning("gold/dim_district not found - run step 6 first; every district will be 'unknown'")

    def process(batch, batch_id: int):
        batch = batch.cache()  # required before querying _corrupt_record
        n_in = batch.count()
        if n_in == 0:
            return
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        raw = batch.withColumn("batch_id", F.lit(batch_id)).withColumn("received_at", F.lit(now))
        raw.write.mode("overwrite").partitionBy("batch_id").json(f"{lake}/bronze/events")

        df = raw.withColumn("district_key", district_key(F.col("district"), alias_map))
        if known is not None:
            df = df.join(known.withColumn("known_district", F.lit(True)), "district_key", "left")
        df = df.withColumn("known_district", F.coalesce(F.col("known_district"), F.lit(False)))

        # duplicates: earlier copy in this batch, or already accepted in a previous batch
        first = F.row_number().over(Window.partitionBy("event_id").orderBy("received_at"))
        df = df.withColumn("_rn", F.when(F.col("event_id").isNotNull(), first))
        silver_path = f"{lake}/silver/events"
        if path_exists(spark, silver_path):
            seen = (spark.read.parquet(silver_path).filter(F.col("batch_id") != batch_id)
                    .select("event_id").distinct().withColumn("_seen", F.lit(True)))
            df = df.join(seen, "event_id", "left")
        else:
            df = df.withColumn("_seen", F.lit(None).cast("boolean"))
        df = df.withColumn("is_duplicate", (F.col("_rn") > 1) | F.coalesce(F.col("_seen"), F.lit(False)))
        df = df.withColumn("reject_reason", reject_reason()).drop("_rn", "_seen").cache()

        valid = (df.filter(F.col("reject_reason").isNull())
                   .withColumn("event_ts", F.to_timestamp("event_time"))
                   .withColumn("event_date", F.to_date("event_ts"))
                   .withColumn("in_scope_5_16", F.col("child_age").between(5, 16))
                   .withColumn("oosc_flag", F.when(F.col("enrollment_status") == "enrolled", 0).otherwise(1))
                   .drop("_corrupt_record", "reject_reason", "is_duplicate", "known_district"))
        rejected = df.filter(F.col("reject_reason").isNotNull()).drop("known_district", "is_duplicate")
        n_ok, n_bad = valid.count(), rejected.count()

        valid.write.mode("overwrite").partitionBy("batch_id").parquet(silver_path)
        rejected.write.mode("overwrite").partitionBy("batch_id").parquet(f"{lake}/silver/events_rejected")

        reconciled = n_ok + n_bad == n_in
        spark.createDataFrame(
            [(batch_id, now, n_in, n_ok, n_bad, reconciled)],
            "batch_id LONG, processed_at STRING, input_rows LONG, valid_rows LONG, rejected_rows LONG, reconciled BOOLEAN",
        ).write.mode("append").parquet(f"{lake}/_meta/stream_batches")
        log.info("batch %d: %d in = %d valid + %d rejected [%s]", batch_id, n_in, n_ok, n_bad,
                 "OK" if reconciled else "MISMATCH")
        if not reconciled:
            raise RuntimeError(f"batch {batch_id} does not reconcile")

        # provisional live KPIs, rebuilt from all accepted events
        allv = spark.read.parquet(silver_path).filter("in_scope_5_16")
        (allv.groupBy("event_date", "district_key", "area")
             .agg(F.count("*").alias("children"), F.sum("oosc_flag").alias("oosc"),
                  F.sum(F.when(F.col("child_gender") == "F", 1).otherwise(0)).alias("girls"),
                  F.sum(F.when(F.col("child_gender") == "F", F.col("oosc_flag")).otherwise(0)).alias("girls_oosc"),
                  F.countDistinct("surveyor_ref").alias("active_surveyors"),
                  F.max("event_ts").alias("last_event_at"))
             .withColumn("oosc_rate", F.round(F.col("oosc") / F.col("children"), 4))
             .coalesce(1).write.mode("overwrite").parquet(f"{lake}/gold/events_district_day"))
        (spark.read.parquet(f"{lake}/silver/events_rejected").groupBy("reject_reason").count()
             .withColumnRenamed("count", "rows")
             .coalesce(1).write.mode("overwrite").parquet(f"{lake}/gold/events_rejections"))
        batch.unpersist()
        df.unpersist()

    return process


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lake", default=os.getenv("LAKE_DIR", "lake"))
    ap.add_argument("--aliases", default="config/district_aliases.csv")
    ap.add_argument("--continuous", action="store_true", help="keep running, check every 10 s")
    args = ap.parse_args()
    lake = lake_uri(args.lake)

    spark = (SparkSession.builder.appName("aser-event-stream")
             .config("spark.sql.sources.partitionOverwriteMode", "dynamic")
             .config("spark.sql.ansi.enabled", "false")
             .config("spark.sql.shuffle.partitions", "4")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    landing = f"{lake}/landing/events"
    if not path_exists(spark, landing):
        sys.exit(f"{landing} does not exist. Run 9_generate_events.py first.")

    stream = (spark.readStream.schema(event_schema())
              .option("mode", "PERMISSIVE")
              .option("columnNameOfCorruptRecord", "_corrupt_record")
              .option("maxFilesPerTrigger", 1)
              .json(landing))
    writer = (stream.writeStream
              .foreachBatch(make_processor(spark, lake, load_district_aliases(Path(args.aliases))))
              .option("checkpointLocation", f"{lake}/_checkpoints/events"))
    writer = writer.trigger(processingTime="10 seconds") if args.continuous else writer.trigger(availableNow=True)
    log.info("stream started (%s) on %s", "continuous" if args.continuous else "available-now", landing)
    q = writer.start()
    try:
        q.awaitTermination()
    except KeyboardInterrupt:
        log.info("stopping stream")
        q.stop()
    spark.stop()


if __name__ == "__main__":
    main()
