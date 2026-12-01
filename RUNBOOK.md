# Runbook: multi-year ASER pipeline

Your 2012 PostgreSQL pipeline (steps 1-3) stays as it is. Steps 4-8 add the multi-year,
distributed (PySpark) path. Commands are for Windows PowerShell; on Linux/Mac use `/` paths
and `export` instead of `$env:`.

```
data/raw/<year>/*.xlsx
   | 4_profile_sources.py      schema-drift report, nothing loaded
   | 5_ingest_bronze.py        lake/bronze/<table>/year=YYYY/   (Parquet, text, untouched values)
   | spark/6_silver_gold.py    lake/silver/*  lake/gold/*  + quality gates (PySpark)
   | 7_load_gold_postgres.py   PostgreSQL schema gold          (serving layer)
   | 8_explore_relationships.py outputs/multiyear/*            (findings + charts)
   v
   | 11_export_dashboard_data.py web/data/dashboard.js
   v
Web dashboard (web/index.html)
```

---

## Part A: one-time setup

**A1. Install Java 17** (Spark needs it). Download "Temurin 17" (adoptium.net), install, tick
"Set JAVA_HOME". Check in a new terminal:
```powershell
java -version        # must say 17 (or 21 for Spark 4)
```

**A2. Windows only: Hadoop helper for Spark** (without it, Spark cannot write files on Windows).
1. Create `C:\hadoop\bin`.
2. Put `winutils.exe` and `hadoop.dll` there (from the `cdarlint/winutils` GitHub repo, folder `hadoop-3.3.x/bin`).
3. Set environment variables (Start > "Edit the system environment variables"):
   `HADOOP_HOME = C:\hadoop`, and add `C:\hadoop\bin` to `Path`. Open a new terminal.

**A3. Python packages** (inside your project folder, ideally in a virtual environment):
```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```
Spark uses this same Python. Tell it so (add to your user environment variables to make it permanent):
```powershell
$env:PYSPARK_PYTHON = (Get-Command python).Source
$env:PYSPARK_DRIVER_PYTHON = $env:PYSPARK_PYTHON
```

**A4. Folder layout.** Move your 2012 files into a year folder and add the other years the same way:
```
data/raw/2012/0tblProvince.xlsx ... 8Gov_School.xlsx
data/raw/2013/...      (whatever files that year has; fewer is fine)
data/raw/2014/...
```
Your old step 1 still works: set `DATA_DIR=data/raw/2012` in `.env`.

**A5. Check everything is wired:**
```powershell
python -m pytest -q          # 13 tests, all should pass
spark-submit --version
```

---

## Part B: every run

**Step 4 - Profile (always first, especially for a new year)**
```powershell
python 4_profile_sources.py --values
```
Read the two tables it prints:
- *Table files per year* - which file was matched to which table. Blank = no file that year (fine).
- *Canonical columns per year* - `ok` found, `-` missing (becomes NULL), `REQ!` blocks the year.

If a year is blocked or a column you need shows `-`:
1. Open `lake/_meta/schema_registry.csv`, filter that year and table, find the column's new name.
2. Add that name to the column's `aliases:` list in `config/schema_map.yaml`.
3. Open `lake/_meta/value_profile.csv` and check codes: if yes/no is coded `1/2`, add
   `true_values: ["1"]` and `false_values: ["2"]` to that column; if gender is `1/2`, add the codes to `gender_values`.
4. Coded columns (2016+: `c001`, `h002` ...): run `python 4b_inspect_columns.py --years <year>`.
   It suggests age / gender / status / id columns and the child-household join key from the data.
   Confirm each with the year's coding manual, then add the column to `aliases`
   (composite keys are written `vcode+hcounter`) and that year's codes to `values_by_year`.
5. Re-run step 4 until it ends with "All N year(s) are ready to ingest".

**Step 5 - Bronze**
```powershell
python 5_ingest_bronze.py                 # all years
python 5_ingest_bronze.py --years 2016    # one year (replaces only 2016)
```
Expected: one line per table with row counts; `lake/_meta/ingest_manifest.csv` updated.

**Step 6 - Silver + Gold on Spark**

Local mode (uses all CPU cores of your PC):
```powershell
spark-submit --master "local[*]" --driver-memory 4g spark/6_silver_gold.py
```
On your Spark cluster (standalone master shown in the Spark UI, usually port 8080):
```powershell
spark-submit --master spark://<MASTER-HOST>:7077 --executor-memory 2g --driver-memory 4g spark/6_silver_gold.py
```
Cluster rule: every worker must see the **same `lake` folder at the same path**. On one PC that is
automatic. If your workers run in Docker, mount the project folder into every container at the same
path and pass `--lake <that path>`.

Expected output: a `Quality gates` block, every line `PASS`, then `wrote ...` lines and
`Done. N children across K year(s) in gold.`

Re-run only one year: `... spark/6_silver_gold.py --years 2016`. Other years' silver/fact
partitions are untouched; dimensions and KPI tables are rebuilt over all years.

**Step 7 - Load PostgreSQL**
```powershell
python 7_load_gold_postgres.py
```
Expected: `[OK]` for every table. Tables appear in pgAdmin under `aser_2012 > Schemas > gold`.

**Step 8 - Findings**
```powershell
python 8_explore_relationships.py
```
Expected: printed findings A-E; CSVs and charts in `outputs/multiyear/`.

**Step 11 - Web dashboard**: `python 11_export_dashboard_data.py`, then open `web/index.html` (see `web/README.md`).
Re-run step 11 after every pipeline run; the dashboard updates itself from the new data.

**Step 9-10 - Event stream (live field submissions)**
```bash
python 9_generate_events.py                       # writes JSON files to lake/landing/events/
spark-submit spark/10_stream_events.py            # processes new files once, then stops
spark-submit spark/10_stream_events.py --continuous   # or keep listening
```
Each micro-batch: raw copy to `bronze/events`, valid rows to `silver/events`, defects to
`silver/events_rejected` (reason per row), reconciliation row in `_meta/stream_batches`,
live KPIs in `gold/events_district_day`. The checkpoint (`lake/_checkpoints/events`) makes
re-runs process each file exactly once; a retried batch overwrites its own partition.
Real app later: point it at the same folder with the same JSON fields (`pipeline/events.py`).

---

## Part C: adding a new survey year (checklist)

1. Copy files to `data/raw/<year>/`.
2. `python 4_profile_sources.py --years <year> --values` - fix aliases/codes until ready.
3. `python 5_ingest_bronze.py --years <year>`
4. `spark-submit ... spark/6_silver_gold.py --years <year>`
5. `python 7_load_gold_postgres.py`, then `python 11_export_dashboard_data.py`.
6. If new district spellings appear (`8_explore` or the dashboard shows near-duplicate districts),
   add `variant,canonical` rows to `config/district_aliases.csv` and re-run steps 4-5 of this list.

---

## Part D: when something fails

| Message | Meaning | Fix |
|---|---|---|
| `several files match table 'x'` | two files look like the same table | pin one in `file_overrides` in the YAML |
| `required column(s) missing` | a key column was renamed | add the new name to `aliases` |
| `no way to place children in a district` | that year lacks every district route | add district name/ID aliases, or a `district`/`village` file |
| `[FAIL] G1` | clean + rejected != raw | should never happen; report a bug with the log in `logs/` |
| `[FAIL] G2 / G3` | duplicate household or child IDs created duplicates | check `silver/child_rejected` (reason `duplicate_child_id`) and the household file |
| `[FAIL] G4` | more than 2% of in-scope children rejected for quality | check `reject_reason` counts; usually a yes/no or status code not mapped (`value_profile.csv`) |
| `[FAIL] G5` | children not linked to a district | IDs don't join; compare ID formats in `schema_registry.csv` |
| `java.io.FileNotFoundException ... winutils` | A2 not done | do A2, open a new terminal |
| `Python worker failed to connect back` | Spark is using another Python | set `PYSPARK_PYTHON` (A3) |
| `Row count mismatch` in step 7 | load rolled back | re-run; the dashboard still shows the previous export |

When a gate fails, **nothing is written** to silver/gold: the dashboard keeps showing the last good data.
The gate log is kept in `lake/_meta/quality_gates` and loaded to `gold.quality_gates` on the next good load.

Logs for every step: `logs/<step>_<timestamp>.log`.

---

## Part E: what to commit to Git

Commit: code, `config/`, `web/`, `cloud/`, `tests/`, docs, sample charts.
Never commit: `.env`, `data/`, `lake/`, `logs/`, `outputs/` (already in `.gitignore`).
