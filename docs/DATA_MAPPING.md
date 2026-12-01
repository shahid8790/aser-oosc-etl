# How each ASER year was mapped (and how we know)

ASER changed its files almost every year: different file sets, renamed columns, and from
2016 onward coded column names (`c001`, `h004`, ...) with year-specific answer codes.
All of it is handled in `config/schema_map.yaml`; this page records the evidence for each choice.

All figures were checked on the full released files (2012-2025).

## 1. Files per year

| Year | Child | Household | Parent | District lookup | Notes |
|---|---|---|---|---|---|
| 2012 | 5tlbHHChild | 4Household | 6Mother_Data | tables 0-3 (province → district → village → village survey) | learning stored as one-hot columns |
| 2013, 2014 | 5HouseholdChildInformation | 4HouseholdSurvey | 6HouseholdParentEducationLevel | tables 0-3 with generic `id` / `name` | |
| 2015 | **2HouseholdSurvey** (child-level) | same file | same file | names in the file | 5ChildDisabilityData is a sub-sample, ignored |
| 2016 | ITAASER2016Child | HouseholdIndicators | Parent | ProvDist (`did` → `dname`) | |
| 2018 | ITAASER2018Child | HOUSEHOLD | PARENT | **VMSurvey** (`vid` → `dname`) | VMSurvey is a CSV named .xlsx |
| 2019 | CHILD | HOUSEHOLD | PARENT | names in the file | |
| 2021 | Child | HOUSEHOLD | PARENT | VILLAGE / names in the file | |
| 2023 | ITAASER2023Child | household.csv (readable names) | none | names in the child file | |
| 2025 | ITA_ASER2025_Child | Household | Parents (not used, §5) | names in the file | coding manual supplied |

## 2. Join keys (all verified: 100% of children find their household)

| Year | child → household | child id |
|---|---|---|
| 2012 | `hhid` → `householdsurvey_id` | `hhcid` |
| 2013-14 | `householdid` → `hh_id` | `child_id` |
| 2015 | one file | `childid` |
| 2016-21 | `hhid` → `hhid` (2021: one duplicated household, de-duplicated) | `cid` |
| 2023 | `hhid` → `householdid` | `id` |
| 2025 | `psu+hhid` → `psu+hhid` | `psu+hhid+cid` (`cid` alone is not unique) |

## 3. Child variables in coded years

| Meaning | 2016-2021 | 2023 | 2025 (manual) | Evidence |
|---|---|---|---|---|
| Age | c001 | c03 | c1 | values 3-16 |
| Gender | c002 | c04 | c2 | see §4 |
| Status 1 never / 2 dropout / 3 enrolled | c003 | c05 | c4 | manual C4; dropout class filled only when code = 2, class grade only when 3 |
| Class | c005 | c10 | c5 | Kachi, KG, 1-10 |
| School type 1 Govt / 2 Pvt / 3 Madrassah / 4 Other | c006 | c11 | c6 | manual C6; same counts pattern as named `institutetype` 2013-15 |
| Reading level 1-5 (5 = story) | c010 | c15 | c11 | level rises with age |
| Maths level (top = division) | c012 | c19 | c13 | scale 1-5 (2016), 1-6 (2018-19), 1-7 (2021+) |
| English level 1-5 | c013 | c20 | c12 | |

## 4. Gender codes differ by year

Two independent checks agree in every year: the larger code (about 57% of children, as the
58% boys in 2012's labelled M/F) also has the lower never-enrolled rate (girls are out of school
more often in every labelled year). The method gives the right answer on 2025, where the manual
confirms 1 = male.

| Year | Boy | Girl |
|---|---|---|
| 2012 | M | F |
| 2013, 2014, 2019, 2023 | 0 | 1 |
| 2015, 2016, 2018 | 0 | -1 |
| 2021 | 1 (and "MALE") | 0 (and "FEMALE") |
| 2025 | 1 | 2 |

Other codes (2, TRANSGENDER) are kept as `U`.

## 5. Household and parent variables in coded years

| Meaning | 2016-2021 | Evidence |
|---|---|---|
| House type 1/2/3 | h002 | same 1/2/3 split as `housetype` 2012-15 |
| House owned | h003 | ~90% yes overall and ~80% when no electricity, as `ishouseowned` 2012-14 |
| Electricity | h004 | when h004 = no, TV is "yes" for only 8-12% (TV needs power) |
| TV | h005 (2021: h005a) | |
| Toilet | h006 | ~70% yes; 38-49% yes when no electricity (2012 named toilet: 32%) |
| Mother age / went to school / class | pr001 / pr004 / pr005 | ages 25-45; "went to school" 35-43%, rising from 27-31% in 2012-14 |

Not mapped in 2016-2021: mobile phone and computer (no column passes the checks).

**2025 parent file not used:** `cm107` ("mother's completed years of education") has only 0.4% zeros
and `cm103` ("mother age") centres on 22-25, which does not fit mothers of children aged 5-16. The
labels and values disagree, so mother's education is "Unknown" for 2025.

2025 household items (manual: h10 electricity, h9 toilet, h12 TV, h14 computer, hh14 house type)
give rural rates close to 2023 and are used.

## 6. Rural / urban

| Years | Coding |
|---|---|
| 2012-2015 | no column; urban samples appear as "... URBAN" districts/provinces → Urban, others Rural |
| 2016-2021 | `area`: 2 = Rural, 1 = Urban (2016, 2018, 2021 all rural; 2019 adds urban blocks) |
| 2023 | text "rural" |
| 2025 | `area`/`arear`: 1 = Rural, 2 = Urban (37% urban) |

## 7. Places

- District names are normalized and unified with `config/district_aliases.csv` (≈60 spellings,
  e.g. GOTKI → GHOTKI, KALLAT → KALAT, BOLAN → KACHHI, "BAJAUR AGENCY" → BAJAUR).
- Provinces: `config/province_aliases.csv`; ex-FATA districts are counted in Khyber Pakhtunkhwa in all years.
- New districts keep their own key; `config/district_parents.csv` gives the 2012 parent
  (e.g. Chaman → Killa Abdullah) as `dim_district.parent_district`.
- 2025 does not include AJK or Gilgit-Baltistan.

## 8. Known comparability limits

- **2025 dropouts**: only 0.4% coded as dropout (≈5% in other years). Total out-of-school is
  comparable; the never-enrolled / dropout split for 2025 is not.
- **2025 learning**: 17% of 5-year-olds read a story (2-3% in other years). Treat 2025 learning
  levels as not directly comparable.
- **2023 learning at district level**: 28 districts show fewer than 10% of class-5 children reading
  a story (1 district in 2021); no test variable explains it. National 2023 learning is shown with
  a caution; the district priority list uses learning from 2021 or earlier.
- **Volatile district-years**: in each survey 3-10 districts move girls' out-of-school rate by more
  than 25 points (e.g. Bhakkar 2025: girls 82% vs boys 3%). Some are plausible (Diamer, Chaman),
  some may be data errors. The priority list pools two surveys and flags these as `data_check`.
- **Unweighted**: 2025 ships sampling weights, earlier years do not; all years are analysed unweighted.
- **Cleaned releases**: ASER's released files drop villages with fewer than 10 households,
  so results differ slightly from ASER's published reports.
