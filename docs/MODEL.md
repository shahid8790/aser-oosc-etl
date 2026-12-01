# Analytical model: grain, keys and metric definitions

Stakeholder: **provincial education planners** (School Education Departments, district
education officers, and NGOs running enrollment drives) deciding *where* to act first and
*on what* (enrollment, girls' access, retention, learning).

## 1. Layers

| Layer | Location | Content | Rerun behaviour |
|---|---|---|---|
| Raw | `raw_*` (PostgreSQL, 2012); `lake/bronze/<table>/year=YYYY/` | files exactly as received, all text, plus `_source_file`, `_row_number`, `_ingested_at` | year folder replaced |
| Clean | `clean_children` / `rejected_children` (2012); `lake/silver/child`, `silver/child_rejected`, `silver/household` | canonical names, typed, decoded; rejected rows keep a `reject_reason` | year partitions replaced |
| Model | `lake/gold/fact_*`, `dim_*` → PostgreSQL `gold.*` | star schema below | facts: year partitions; dims: rebuilt |
| Serve | `gold.kpi_*`, `outputs/multiyear/*.csv`, web dashboard | KPIs, priority list, dashboard | rebuilt |
| Live (provisional) | `lake/landing/events` → `bronze/events` → `silver/events(_rejected)` → `gold/events_district_day` | simulated field submissions | batch partitions replaced |

## 2. Tables and grain

| Table | Grain (one row per…) | Key | Main columns |
|---|---|---|---|
| `fact_child` | child aged 5-16 per survey year | `child_key` = year_childid | district_key, province_name, area, age, age_band, gender, enrollment_status, oosc/never/dropped flags, institution_type, class_grade, reading/math/english level, can_* flags, household attributes, mother_education_band |
| `fact_household` | household per survey year | `household_key` | district_key, area, facilities, house type, children_5_16, oosc_children |
| `dim_district` | district (all years) | `district_key` | district_name, province_name (latest), parent_district (2012 boundary), first/last year, in_every_year |
| `dim_year` | survey year | `year` | districts_covered |
| `dim_age` | age | `age` | age_band, age_band_order |
| `kpi_district_year` | district × year × area | (year, district_key, area) | counts, rates, 95% CI, gender gap, change vs previous survey, learning rates, risk tier, rank |
| `kpi_factor_year` | year × area × factor × level | (year, area_scope, factor, level) | children, oosc, oosc_rate, share_of_children |
| `kpi_learning_year` | year × area × province × gender × school type × age band | all six | assessed, story/division/English counts and rates |
| `kpi_district_priority` | district (latest) | `district_key` | priority_rank, tier, score, main_driver, data_check, indicators, component scores |
| `kpi_school_supply` | district × year | (year, district_key) | government / private schools surveyed, private_share |
| `quality_gates` | gate × year × run | (run_id, year, gate) | detail, passed |
| `dq_rejections` | year × reason | (year, reject_reason) | rows |
| `events_district_day` | event date × district × area | (event_date, district_key, area) | live children, oosc_rate, active_surveyors |

`fact_child` and `fact_household` share the dimensions but are not linked to each other
(no ambiguous filter paths). Household attributes are copied onto each child row.

## 3. Metric definitions

Population unless stated: children aged **5-16** in `fact_child` (ASER's reporting bracket).
All rates are unweighted sample proportions.

| Metric | Definition | Numerator / denominator | Notes |
|---|---|---|---|
| Out-of-school (OOSC) rate | share of children not currently enrolled | never enrolled + dropped out / all children | |
| Never-enrolled share of OOSC | | never enrolled / OOSC | 2025 split not comparable |
| Girls' / boys' OOSC rate | OOSC rate among girls / boys | | gender `U` excluded |
| Gender gap (pp) | girls' rate − boys' rate, × 100 | | positive = girls worse off |
| 95% CI | Wilson score interval of the OOSC rate | | wider = less certain |
| Change vs previous survey (pp) | rate − rate in the district's previous survey year, × 100 | | survey years are not consecutive |
| Risk tier | percentile of OOSC rate among districts in the same year and area: ≤33% Low, ≤66% Medium, else High | | relative, not absolute |
| Can read a story | reading level 5 on ASER's tool (beginner, letters, words, sentences, story) | children at level 5 / children assessed | |
| Can do division | maths level = top of that year's scale (5 in 2012-16, 6 in 2018-19, 7 from 2021) | / children assessed in maths | |
| Can read an English sentence | English level 5 | / children assessed in English | |
| Class-5 story rate | can read a story, among enrolled class-5 children assessed | | ASER's headline learning indicator |
| Learning poverty (class 5) | 1 − class-5 story rate | | |
| Private advantage (pp) | private − government class-5 story rate, × 100 | | |
| Risk ratio | OOSC rate without an asset / rate with it (95% CI on log scale) | | association, not cause |
| **Comparable** (trend) measures | same metric limited to **rural** children in Balochistan, ICT, KP, Punjab, Sindh | | regions present in every year |

## 4. District priority score (`kpi_district_priority`)

Built for the question *"Which districts should get attention first, and why?"*

1. **Recent level** = each district's two latest surveys pooled (rural; a survey counts with ≥150
   children; pooled ≥300). Pooling halves the noise of single district-years.
2. **Indicators**: OOSC rate, gender gap, learning poverty (latest year with reliable learning
   data, 2021 or earlier; ≥30 class-5 children assessed), change = recent pool − earliest pool
   (only when the pools do not overlap).
3. Each indicator becomes a **percentile score 0-1 among ranked districts** (1 = worst). A missing
   indicator gets 0.5 (neutral).
4. **Priority score** = 100 × weighted average: OOSC 40%, gender gap 20%, learning 20%, change 20%.
5. **Tiers**: rank 1-20 Priority 1, 21-40 Priority 2, the rest Monitor.
6. **main_driver** = the component contributing most; **data_check** warns when the latest
   survey moved girls' rate by more than 25 points (verify before acting).

All thresholds and weights are in `config/schema_map.yaml` → `settings.priority`; changing them
and re-running step 6 updates the list. The score ranks districts relative to each other; it is
a starting point for discussion, not an allocation formula.

## 5. Live feed metrics (provisional)

`events_district_day`: children 5-16 reported today, provisional OOSC rate, active surveyors,
last event time. Shown separately and labelled *provisional*; never mixed into survey KPIs.
