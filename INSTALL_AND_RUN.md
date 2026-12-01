# Install and run

How to set up the tools and run the whole pipeline on your own machine.
Tested on Ubuntu 24.04 under WSL2 (Windows 11). It also runs on any Linux or macOS, and on
Windows itself with the extra Spark step below.

## 1. Software requirements

| Tool | Version | Used for |
|---|---|---|
| Python | 3.10-3.12 | all scripts |
| Java (JDK) | 17 or 21 | Spark (PySpark needs a JVM) |
| PostgreSQL | 14 or newer (tested 16) | serving layer, schema `gold` |
| Python packages | `requirements.txt` (pandas, SQLAlchemy, psycopg2, PySpark 3.5-4.x, pyarrow, pyyaml, pytest, ...) | installed with pip |
| A web browser | any recent one | the dashboard (`web/index.html`) |

No separate Spark install is needed: `pip install pyspark` includes it. A standalone cluster
(master + worker) is optional; every Spark script also runs in local mode.

### Install the tools

**Ubuntu / WSL**
```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip openjdk-21-jdk postgresql
sudo service postgresql start
```

**macOS** (Homebrew)
```bash
brew install python@3.12 openjdk@21 postgresql@16
brew services start postgresql@16
```

**Windows (native)**
1. Install Python 3.12, a JDK 17/21 (e.g. Eclipse Temurin) and PostgreSQL 16 with their installers.
2. Spark on Windows also needs Hadoop's helper files to write Parquet: download `winutils.exe`
   and `hadoop.dll` for Hadoop 3.x, put them in `C:\hadoop\bin`, then set
   `HADOOP_HOME=C:\hadoop` and add `%HADOOP_HOME%\bin` to `PATH`.
3. Use the same commands below in PowerShell, with `.venv\Scripts\activate` to activate the
   environment and `copy` instead of `cp`.

WSL2 avoids step 2 and is the setup the project was tested on.

## 2. Set up the project

```bash
cd ASER_OOSC_code
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env                 # then put your PostgreSQL user and password in .env
createdb -U postgres aser_2012       # or create the database in pgAdmin

pytest                               # all tests should pass
```

On Linux, set a password for the `postgres` user first if it has none:
`sudo -u postgres psql -c "ALTER USER postgres PASSWORD 'your_password';"`

## 3. Get the data

The ASER survey files are not included (licence and size). Download the yearly releases from
ASER Pakistan and put each year's files in its own folder:

```
data/raw/2012/*.xlsx
data/raw/2013/*.xlsx
...
data/raw/2025/*.csv
```

File names may differ by year; `config/schema_map.yaml` matches them by pattern.

## 4. Run the pipeline

Run from the project folder with the environment active.

| Step | Command | Result |
|---|---|---|
| 1 | `DATA_DIR=data/raw/2012 python 1_extract.py` | 2012 raw tables in PostgreSQL (local-first baseline) |
| 2 | `python 2_transform.py` | 2012 clean tables + quality gates |
| 3 | `python 3_visualize.py` | 2012 findings and charts in `outputs/` |
| 4 | `python 4_profile_sources.py` | schema-drift report for all years (nothing loaded) |
| 5 | `python 5_ingest_bronze.py` | `lake/bronze/` (Parquet, one folder per year) |
| 6 | `spark-submit --driver-memory 4g spark/6_silver_gold.py` | `lake/silver/`, `lake/gold/`, 80 quality gates |
| 7 | `python 9_generate_events.py --files 5 --events 500` | simulated field events in `lake/landing/events` |
| 8 | `spark-submit spark/10_stream_events.py` | events validated, quarantined, counted |
| 9 | `python 7_load_gold_postgres.py` | gold tables in PostgreSQL schema `gold` |
| 10 | `python 8_explore_relationships.py` | findings, charts, `outputs/multiyear/district_priority_list.csv` |
| 11 | `python 11_export_dashboard_data.py` | `web/data/dashboard.js` |
| 12 | open `web/index.html` in a browser | the 9-page dashboard |

Windows PowerShell, step 1: `$env:DATA_DIR="data/raw/2012"; python 1_extract.py`.
`python spark/6_silver_gold.py` works too (local mode, all CPU cores).

**Expected results:** 2,170,886 children across 10 years, all 80 gates `[PASS]`, out-of-school
rate (rural, 5 regions) 26.0% in 2012 and 15.0% in 2025. For 2012 alone: 216,125 children, 24.0%.

**Dashboard only:** `web/data/dashboard.js` is already included, so `web/index.html` opens
without running anything.

### Optional: Spark standalone cluster

```bash
export SPARK_LOCAL_IP=127.0.0.1      # needed on WSL
spark-class org.apache.spark.deploy.master.Master --host localhost                      # terminal 1
spark-class org.apache.spark.deploy.worker.Worker --host localhost spark://localhost:7077  # terminal 2
spark-submit --master spark://localhost:7077 --driver-memory 4g --executor-memory 3g spark/6_silver_gold.py
```
Spark UI: http://localhost:8080.

### Re-run one year

`python 5_ingest_bronze.py --years 2025` then `spark-submit spark/6_silver_gold.py --years 2025`.
Only that year is replaced; nothing is doubled.

## 5. Common problems

| Message | Fix |
|---|---|
| `password authentication failed` | the password in `.env` must match PostgreSQL's (no quotes or spaces) |
| `JAVA_HOME is not set` / Java not found | install a JDK 17/21 and open a new terminal |
| `OutOfMemoryError` | use `--driver-memory 3g`, or close other programs |
| Windows: `HADOOP_HOME and hadoop.home.dir are unset` | install `winutils.exe` (section 1) |
| a gate shows `[FAIL]` | nothing was written for that year; see `RUNBOOK.md` |

Operations, adding a new survey year and failure handling: [`RUNBOOK.md`](RUNBOOK.md).
