# Cloud-aware option: Azure storyboard (testable)

The same code runs in the cloud. Only paths and secrets change. This storyboard maps
every local step to an Azure service and gives a check you can run to prove each step works.

## Target architecture

```
SharePoint / manual upload
        |
        v
ADLS Gen2  container: landing/aser/<year>/*.xlsx            (raw files, read-only after upload)
        |  ADF pipeline "pl_aser_yearly" (parameter: years)
        v
Databricks job 1: 5_ingest_bronze.py   -> lake/bronze/<table>/year=YYYY/
Databricks job 2: 6_silver_gold.py     -> lake/silver/*, lake/gold/*, lake/_meta/*
        |
        v
Azure Database for PostgreSQL (schema gold)  <- 7_load_gold_postgres.py
        |
        v
11_export_dashboard_data.py -> Azure Static Web Apps (web dashboard, refreshed after each run)
```

Microsoft Fabric alternative: Lakehouse Files = lake; Notebook activities = Databricks jobs;
the dashboard export can read the gold tables from the Lakehouse SQL endpoint.

## Local-to-cloud mapping

| Local | Azure | What changes in code |
|---|---|---|
| `data/raw/<year>/` | ADLS `landing` container, mounted as a Unity Catalog Volume `/Volumes/aser/raw/landing` | `--raw-root /Volumes/aser/raw/landing` |
| `lake/` | ADLS `lake` container as Volume `/Volumes/aser/lake/files` | `--lake /Volumes/aser/lake/files` |
| `spark-submit` on PC | Databricks job cluster (Spark 3.5+/4.x) | nothing (script reads the same args) |
| `.env` password | Azure Key Vault secret `pg-password`, read by Databricks secret scope | `PG_PASSWORD` set from the secret scope |
| PostgreSQL on PC | Azure Database for PostgreSQL Flexible Server | `PG_HOST` |
| Manual run order | ADF pipeline `adf_pipeline.json` | none |

`6_silver_gold.py` treats paths starting with `/Volumes`, `/dbfs` or containing `://` (e.g.
`abfss://lake@<account>.dfs.core.windows.net/`) as-is, so no code edit is needed.

## Steps, with acceptance tests

| # | Step | Acceptance test (how you prove it) |
|---|---|---|
| 1 | Create storage account (ADLS Gen2, hierarchical namespace ON), containers `landing`, `lake` | `az storage fs list --account-name <acct>` lists both |
| 2 | Upload `data/raw/2012/...` to `landing/aser/2012/` | file count in portal = 9 |
| 3 | Create Databricks workspace + Volumes over both containers | in a notebook: `dbutils.fs.ls("/Volumes/aser/raw/landing/2012")` shows 9 files |
| 4 | Upload the repo to Databricks Repos (or Workspace files) | `%sh ls /Workspace/Repos/<you>/aser` shows the scripts |
| 5 | Run profile: `python 4_profile_sources.py --raw-root ... --lake ...` | `_meta/drift_report.csv` has no `REQ!`; exit code 0 |
| 6 | Run ingest for 2012 | `_meta/ingest_manifest.csv` row counts equal the local run |
| 7 | Run `6_silver_gold.py --lake /Volumes/aser/lake/files` | all gates PASS; 2012 child count = 216,125 (same as local) |
| 8 | Key Vault + secret scope; set `PG_*` env in the job | `7_load_gold_postgres.py` prints OK for every table |
| 9 | Import `adf_pipeline.json`, link to Databricks | Trigger with `years = ["2012"]`; run succeeds; re-trigger: same counts (rerun-safe) |
| 10 | Run `11_export_dashboard_data.py` against the Azure server; deploy `web/` to Azure Static Web Apps | dashboard totals match the local dashboard |

**Reconciliation test for the whole migration:** the 2012 numbers from the cloud run must equal the
local run exactly (216,125 children, 24.0% OOSC). Any difference means a path or config differs.

## Security assumptions

- Raw and bronze contain personal data (household head, surveyor names). Only the pipeline's
  managed identity and the data engineer can read `landing` and `lake/bronze`. Analysts get
  read access to `lake/gold` and the `gold` PostgreSQL schema only.
- No secrets in code or notebooks: Key Vault + secret scope. `.env` is local only and git-ignored.
- Storage: public network access disabled, private endpoints, encryption at rest (default).
- PostgreSQL: Entra ID authentication or a least-privilege `gold_reader` role with
  `GRANT USAGE ON SCHEMA gold` and `GRANT SELECT ON ALL TABLES IN SCHEMA gold`.

## Cost control

Job clusters (not all-purpose), auto-terminate 10 minutes, smallest node type: the full multi-year
data is a few million rows, which one small worker handles.
