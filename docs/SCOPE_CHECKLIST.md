# Minimum scope checklist

| Requirement | Done | Evidence |
|---|---|---|
| Ingest at least one batch source | ✅ | ASER 2012-2025, 10 survey years: `1_extract.py` (2012 → PostgreSQL), `5_ingest_bronze.py` (all years → Parquet) |
| One (optional) event source | ✅ | `9_generate_events.py` (simulated field submissions) → `spark/10_stream_events.py` (Structured Streaming, checkpointed) |
| Preserve raw data | ✅ | `raw_*` tables; `lake/bronze` (values untouched, all text, lineage columns); `bronze/events` (every line as received) |
| Validated clean data | ✅ | `clean_children`; `silver/child`, `silver/household`; `silver/events` |
| Rejected / quarantine path | ✅ | `rejected_children`; `silver/child_rejected` and `silver/events_rejected`, each row with `reject_reason`; summaries in `gold.dq_rejections`, `gold.events_rejections` |
| Analytical model with explicit grain | ✅ | [`docs/MODEL.md`](MODEL.md) §2 |
| Metric definitions | ✅ | [`docs/MODEL.md`](MODEL.md) §3-5 |
| Dashboard / governed output for a named stakeholder | ✅ | Web dashboard ([`web/`](../web/README.md), 9 pages) for provincial education planners; governed district priority list (`outputs/multiyear/district_priority_list.csv` and the "Where to act" page, rules in config) |
| Row-count / total reconciliation | ✅ | gates G1 (clean + rejected = raw), G2 (no join loss), G6 (KPI totals = fact), cross-year total; loader compares Parquet vs database rows; stream: input = valid + rejected per batch |
| Rerun safety | ✅ | year partitions replaced (bronze, silver, facts); single-transaction loads; nothing written if a gate fails; stream checkpoint + batch-id partitions |
| Logs | ✅ | `logs/<step>_<timestamp>.log`; gate history `gold.quality_gates`; stream history `gold.stream_batches` |
| Tests | ✅ | `tests/`: schema mapping for every real year, event source, Spark decoding and quarantine rules, dashboard export reconciliation |
| Runbook | ✅ | [`INSTALL_AND_RUN.md`](../INSTALL_AND_RUN.md) (requirements, run order, expected results), [`RUNBOOK.md`](../RUNBOOK.md) (operations, failures) |
| Architecture | ✅ | README "Architecture" |
| Security assumptions | ✅ | README "Security assumptions"; [`cloud/AZURE_STORYBOARD.md`](../cloud/AZURE_STORYBOARD.md) |
| Limitations | ✅ | README "Limitations"; [`docs/DATA_MAPPING.md`](DATA_MAPPING.md) §8 |
| Next improvements | ✅ | README "Next steps" |

## Scope rule

1. **One trustworthy flow first:** 2012 Excel → PostgreSQL → SQL layers → quality gates → charts (steps 1-3), completed and reconciled (216,125 + 37,779 = 253,904).
2. **Then more data sources:** all survey years through the same quality rules; 2012 reproduces exactly in the new flow.
3. **Then real-time and cloud:** event stream kept separate and provisional; cloud documented as a testable storyboard.

## Three finishable options

| Option | Status | Evidence |
|---|---|---|
| Local-first | ✅ | Python + PostgreSQL + charts, steps 1-3 |
| Distributed | ✅ | PySpark batch on a Spark standalone cluster (steps 4-8) + Structured Streaming event feed (steps 9-10) |
| Cloud-aware | ✅ storyboard | `cloud/AZURE_STORYBOARD.md` + `cloud/adf_pipeline.json` (testable, same code) |
