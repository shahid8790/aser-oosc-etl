# ASER Pakistan: Out-of-School Children Data Platform (2012-2025)

A data engineering project that turns 10 years of Pakistan's ASER household survey into one
comparable dataset of **2.17 million children** and a ranked list of the districts that need
help first, shown in a 9-page decision dashboard.

![Where to act page of the dashboard](docs/screenshots/act.png)

**Status: complete.** It started as a 2012 ETL pipeline and now has two flows:
- **Local-first (steps 1-3):** ASER 2012 into PostgreSQL with SQL transforms and quality gates.
- **Distributed, multi-year (steps 4-11):** all 10 survey years through a Parquet medallion lake
  (bronze, silver, gold) on PySpark, with schema-drift handling, a Spark Structured Streaming path
  for field events, PostgreSQL `gold`, and a web dashboard. Cloud mapping in [`cloud/`](cloud/AZURE_STORYBOARD.md).

| | |
|---|---|
| Data | ASER Pakistan 2012, 2013, 2014, 2015, 2016, 2018, 2019, 2021, 2023, 2025 |
| Volume | 2.54 million raw child rows, 2.17 million children aged 5-16 |
| Quality | 8 gates x 10 years, all 80 passed; rejected rows quarantined with a reason |
| Stack | Python, PySpark 4, Spark Structured Streaming, Parquet, PostgreSQL, HTML/CSS/JavaScript |
| Run it | [`INSTALL_AND_RUN.md`](INSTALL_AND_RUN.md) (requirements, install, run order, expected results) |

The analysis is descriptive. There is no predictive model yet (see [Limitations](#limitations) and [Next steps](#next-steps)).

## What it found: 2012-2025

Rural children aged 5-16 in the five regions surveyed every year (details: [`docs/INSIGHTS.md`](docs/INSIGHTS.md)):

| | 2012 | 2019 | 2021 | 2023 | 2025 |
|---|---|---|---|---|---|
| Out of school | 26.0% | 19.4% | 21.9% | 15.6% | 15.0% |
| Girls vs boys | 36.7% vs 18.9% | 25.6% vs 14.8% | 26.0% vs 18.9% | 19.3% vs 12.5% | 17.4% vs 13.5% |
| Class 5 can read a story | 49% | 57% | 53% | 43% | 50%* |

- The gender gap fell from 18 to 4 percentage points; COVID-19 pushed the rate up in 2021, mainly boys and dropouts.
- A mother's schooling is the strongest household link (2-3x lower out-of-school rate).
- About half of class-5 children cannot read a class-2 story, and the private-school advantage shrank from 10-20 points to 3-4.

\* 2025 learning results are not directly comparable (see [`docs/DATA_MAPPING.md`](docs/DATA_MAPPING.md) §8).

## What it found: 2012 deep dive

All numbers below are printed by `3_visualize.py` (children aged 5-16, ASER 2012).

| Finding | Value |
|---|---|
| Children analysed | 216,125 |
| Out of school | 51,835 (24.0%) |
| ...of whom never enrolled | 42,823 (83%) |
| ...of whom dropped out | 9,012 (17%) |
| Out-of-school rate, girls vs boys | 33.2% vs 17.8% |
| Highest-rate district | Dera Bugti, 75.2% (1,269 children sampled) |
| Districts with data | 142 |

The largest single age group among out-of-school children is age 5 (8,792 children), which fits the 83% never-enrolled figure: most of these children never started.

`3_visualize.py` writes the charts for this section to `outputs/charts/` (top districts, gender, age, risk tiers).

## Dashboard

A static web dashboard (`web/index.html`, plain HTML/CSS/JavaScript, no server, no internet)
for provincial education planners. Nine pages, each answering one decision question:
Overview · Where to act (district priority list) · Districts · District profile · Girls & age ·
What goes with it (household factors, district correlations) · Learning · Live fieldwork · Data quality.
Every title and finding is computed from the data, so it stays correct after each refresh. Guide: [`web/README.md`](web/README.md).

The exported data (`web/data/dashboard.js`) is included and holds aggregates only, so the
dashboard opens straight from the repository: download it and open `web/index.html`.

| Overview | Districts | Data quality |
|---|---|---|
| ![Overview](docs/screenshots/overview.png) | ![Districts](docs/screenshots/districts.png) | ![Data quality](docs/screenshots/quality.png) |

## Architecture

```mermaid
flowchart LR
    subgraph SRC[Sources]
      X[ASER Excel/CSV<br/>2012-2025, 10 years]
      E[Field app events<br/>simulated JSON stream]
    end
    subgraph LOCAL[Local-first: 2012]
      R[(PostgreSQL raw_*)] --> C[clean_children<br/>+ rejected_children] --> K[district_kpis] --> V[charts]
    end
    subgraph LAKE[Distributed: Spark lakehouse]
      B[(bronze<br/>raw, per year)] --> S[silver<br/>clean + quarantine] --> G[gold<br/>facts, dims, KPIs,<br/>priority list]
      EL[(landing/events)] --> ES[stream: bronze/silver/<br/>quarantine events] --> EG[gold/events_district_day<br/>provisional]
    end
    X -->|1_extract| R
    X -->|4 profile, 5 ingest| B
    E -->|9 generate| EL
    G -->|7 load| PG[(PostgreSQL gold.*)]
    EG -->|7 load| PG
    PG -->|11 export| WEB[Web dashboard<br/>HTML/CSS/JS<br/>education planners]
    G -->|8 explore| CSV[findings +<br/>district priority CSV]
```

| Layer | Grain | Detail |
|---|---|---|
| Raw / bronze | as received | [`docs/MODEL.md`](docs/MODEL.md) §1 |
| Clean / silver | child, household, event | rejected rows kept with a reason |
| Model / gold | child-year, household-year, district | [`docs/MODEL.md`](docs/MODEL.md) §2 |
| Serve | district-year KPIs, priority list, web dashboard (`web/`) | metric definitions: [`docs/MODEL.md`](docs/MODEL.md) §3-5 |

The 2012 flow (steps 1-3) and the multi-year flow (steps 4-8) give identical 2012 results.
Minimum-scope evidence: [`docs/SCOPE_CHECKLIST.md`](docs/SCOPE_CHECKLIST.md).

## Security assumptions

- **Personal data stays in the raw layer.** Household-head and surveyor names exist only in
  `raw_*` / bronze. Silver and gold carry only canonical analytical columns; events use random tokens.
- **Least access.** Raw/bronze: pipeline account and data engineer only. Analysts and the dashboard export:
  read-only on `gold` (e.g. a `gold_reader` role with `SELECT` on schema `gold`).
- **No secrets in code.** Database credentials come from `.env` (git-ignored) locally, Key Vault in the cloud.
- **Local by default.** PostgreSQL listens on localhost; opening it to other machines is a
  conscious step done only with a strong password, never exposed to the internet.
- **Data not in Git.** `data/`, `lake/`, `logs/`, `outputs/` are git-ignored; ASER data is shared
  under ITA's terms and is not redistributed by this repo.
- **Integrity.** Ingest manifest stores a SHA-256 prefix per source file; quality gates block bad loads.

## Quality gates

`2_transform.py` runs in one transaction. If any gate fails, it rolls back and writes nothing.

1. `clean + rejected = raw`: no record is silently dropped (216,125 + 37,779 = 253,904)
2. No child is lost in the five-table join (216,125 in, 216,125 out)
3. Every child aged 5-16 has exactly one of the three enrollment flags (never enrolled / dropped out / enrolled)
4. District totals add up to the fact table

Full output of a real run: [`docs/sample_run_output.txt`](docs/sample_run_output.txt).

The multi-year Spark job runs eight gates **per year before writing anything**: G1 clean + rejected = raw,
G2 no child lost or duplicated in joins, G3 unique child key, G4 quality rejects ≤ 2%, G5 districts
resolved ≥ 99%, G6 KPI totals = fact, G7 year not empty, G8 ≥ 95% of children linked to a household.
The event stream reconciles every micro-batch (input = valid + rejected).

## Design decisions

- **Transformations are SQL, run inside PostgreSQL.** Pandas is used only to read the results and analyse them.
- **Bad records are quarantined, not deleted.** Children outside ages 5-16, or with no age, go to `rejected_children`.
- **Personal data stops at the raw layer.** Household-head and surveyor names are not carried into `clean_households`.
- **Credentials live in environment variables**, never in code.
- **Safe to re-run:** every derived table is dropped and rebuilt.

## Data notes

- Enrollment status is stored as three separate flag columns (never enrolled, dropped out, enrolled) rather than one categorical column. Gate 3 verifies that exactly one is set for every child in scope.
- Facility fields (electricity, toilet, mobile, TV, computer use) use Microsoft Access-style booleans: `-1` = yes, `0` = no, blank = not asked. The multi-year pipeline decodes them (and every later year's codes) into Yes / No / Unknown.

## Run it

Software needed: Python 3.10-3.12, Java 17/21 (for PySpark) and PostgreSQL 14+. Python packages are in
`requirements.txt`. Install steps for Linux, macOS and Windows, the full run order and expected
results: [`INSTALL_AND_RUN.md`](INSTALL_AND_RUN.md).

```bash
pip install -r requirements.txt
cp .env.example .env               # your PostgreSQL user/password
# ASER files in data/raw/<year>/
python 4_profile_sources.py && python 5_ingest_bronze.py
spark-submit spark/6_silver_gold.py
python 7_load_gold_postgres.py && python 8_explore_relationships.py
python 11_export_dashboard_data.py # then open web/index.html
```

## Multi-year pipeline (distributed)

Survey files change from year to year: fewer files, renamed columns, different codes. The
multi-year flow absorbs this through one config file, [`config/schema_map.yaml`](config/schema_map.yaml):

| Drift | How it is handled |
|---|---|
| File renamed | files are matched to logical tables by name pattern; odd names are pinned in `file_overrides` |
| Fewer files | optional tables become NULL; household columns fall back to the child file; district is found by whichever route the year has |
| Column renamed | alias lists; Spark takes the first non-empty alias (`COALESCE`) per row |
| Column type changes | bronze stores text; types are applied in silver; bad values become NULL and are counted |
| Codes change (1/-1/Yes, M/Boy) | value lists in `settings`, checked with `4_profile_sources.py --values` |
| District spelling changes | names normalized + `config/district_aliases.csv` -> one `district_key` across years |
| New columns | listed as "unmapped" by the profiler; never break a load |

Quality gates run per year **before** anything is written (clean + rejected = raw, no join loss,
unique child keys, quality-reject and unresolved-district limits, KPI totals = fact). Silver and
fact tables are partitioned by year, so re-running one year replaces only that year.

Gold model (star schema): `fact_child` and `fact_household` (two facts) with `dim_year`,
`dim_district`, `dim_age`, plus `kpi_district_year` (rates with 95% CI, gender gap, change vs
previous survey, risk tier), `kpi_factor_year` (OOSC rate by every household factor) and data-quality tables.

How to run: [`RUNBOOK.md`](RUNBOOK.md). Dashboard: [`web/README.md`](web/README.md).

## Limitations

- **Survey design changes.** Files, columns and codes change by year; every mapping and its evidence is in [`docs/DATA_MAPPING.md`](docs/DATA_MAPPING.md). 2025 lacks AJK/Gilgit-Baltistan, records almost no dropouts, and its learning levels and parent data are not comparable.
- **Cleaned release files.** ASER removed villages with fewer than 10 households, so numbers differ slightly from ASER's published reports.
- **Descriptive only.** The patterns show where and for whom the rates are highest, not why.
- **Sample, not census, and unweighted.** District rates carry 95% confidence intervals in `kpi_district_year`; 2025 sampling weights are not applied, so all years are treated alike.
- **Risk tiers are relative.** They are percentile cut-offs of the 142 districts, so a "low risk" district can still have a high absolute rate.
- **Not used yet:** school facilities, funding and teacher data (loaded in bronze); mobile phone and computer for 2016-2021 (no verifiable column).

## Next steps

- Apply 2025 sampling weights and compare weighted vs unweighted results
- Add school-facility indicators (toilets, boundary walls, teacher attendance) to the learning analysis
- ~~Add further survey years and make the pipeline year-aware~~ (done: steps 4-8)
- Replace the simulated event feed with a real field-app export (same schema and quarantine rules)
- Add a predictive model, only if it beats a simple baseline
- Extend automated tests (schema logic is covered in `tests/`; add a small Spark test)

## Project structure

```
db.py                       shared settings, reads credentials from the environment
1_extract.py                2012: Excel -> PostgreSQL raw layer
2_transform.py              2012: SQL layers + quality gates
3_visualize.py              2012: findings, risk tiers, charts
4_profile_sources.py        all years: schema-drift report
5_ingest_bronze.py          all years: Excel -> Parquet bronze (partitioned by year)
spark/6_silver_gold.py      PySpark silver + gold + quality gates + district priority
9_generate_events.py        event source: simulated field submissions (JSON)
11_export_dashboard_data.py gold -> web/data/dashboard.js (aggregates only)
web/                        static dashboard: index.html, style.css, app.js (9 pages, no server needed)
spark/10_stream_events.py   Structured Streaming: validate, quarantine, live KPIs
7_load_gold_postgres.py     gold -> PostgreSQL schema gold (serving layer)
8_explore_relationships.py  trends, risk ratios, district correlations
pipeline/                   shared schema-resilience logic, readers, logging
config/                     schema_map.yaml (all years), district/province aliases, district parents
4b_inspect_columns.py       find coded columns in a new year (age/gender/status/keys)
INSTALL_AND_RUN.md          software requirements, install, run order, expected results
web/                        HTML/CSS/JavaScript decision dashboard (9 pages)
cloud/                      Azure storyboard + ADF pipeline JSON
tests/                      unit tests (pytest)
RUNBOOK.md                  how to run, add a year, and fix failures
docs/                       sample charts and a full sample run
data/raw/<year>/            put raw files here (not committed)
```

## Credit

Data: ASER Pakistan 2012 (Idara-e-Taleem-o-Aagahi). Not affiliated with or endorsed by ASER Pakistan.
