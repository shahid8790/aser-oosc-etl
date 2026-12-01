# Findings: ASER Pakistan 2012-2025

Population for every trend: **rural children aged 5-16** in the five regions surveyed in every
year (Balochistan, ICT, Khyber Pakhtunkhwa, Punjab, Sindh). Unweighted sample; associations,
not causes. Numbers are reproduced by `8_explore_relationships.py` (they were first computed on
the full files with a pandas cross-check of the same rules; your run should match).

## 1. Out-of-school rate fell from 26% to 15%, and the gender gap almost closed

| | 2012 | 2015 | 2019 | 2021 | 2023 | 2025 |
|---|---|---|---|---|---|---|
| All | 26.0% | 22.2% | 19.4% | 21.9% | 15.6% | 15.0% |
| Girls | 36.7% | 31.2% | 25.6% | 26.0% | 19.3% | 17.4% |
| Boys | 18.9% | 16.4% | 14.8% | 18.9% | 12.5% | 13.5% |
| Gap (pp) | 17.8 | 14.8 | 10.8 | 7.1 | 6.8 | 3.9 |

## 2. COVID-19 reversed progress in 2021, mostly through boys and dropouts

From 2019 to 2021 the rate rose 19.4% → 21.9%. Boys rose 14.8% → 18.9%; girls barely moved.
Dropouts grew from 32% to 42% of out-of-school children. By 2023 the rate was back below 2019.

## 3. Provinces: Sindh improved most, Balochistan stays highest

Rural out-of-school rate, 2012 → 2023: Sindh 33% → 15%, Punjab 17% → 7%,
Khyber Pakhtunkhwa 21% → 11%, Balochistan 37% → 25%.

## 4. A mother's schooling is the strongest household link

Children whose mother never went to school are out of school **2-3x** as often as children whose
mother did (2012: 29.8% vs 11.7%; 2019: 23.4% vs 11.2%), and 4-5x as often as children whose mother
completed matric or more (2019: 5-6%). The share of mothers who went to school rose from about
23% (2012) to about 40% (2019-2021).

## 5. Poverty proxies matter, but less than mother's education

Kacha (mud) house: 34% out of school in 2012, 22% in 2023; pacca house: 14% → 8%.
No electricity: 32.5% vs 19.5% with electricity (pooled).

## 6. Learning has barely moved: about half of class-5 children cannot read a story

Class-5 children who can read a class-2 story: 49% (2012), 53% (2015), 57% (2019 peak),
53% (2021), 43% (2023). Division follows the same path (43% → 54% → 34%).
The 2023 fall may partly reflect testing differences (several districts show implausibly low
values), so the post-COVID drop should be read with caution.

## 7. The private-school learning advantage has shrunk

Class-5 story reading, private minus government: +10 to +20 points every year 2012-2021,
only +3 to +4 points in 2023 and 2025 (government 43-49%, private 46-53%).

## 8. Dropout is an adolescent problem; adolescent girls improved most

Dropped out by age: 0.6% at 5, 4.7% at 10, 18% at 16. Girls aged 14-16 out of school:
49% (2012) → 29% (2023) → 20% (2025).

## 9. Persistent hotspots

Musakhel and Sherani (Balochistan) are in the worst fifth of districts in at least 8 of the 10
survey years. Largest improvements 2012-2023 include Khuzdar, Dera Bugti, Torghar and Mirpur Khas.
(Killa Abdullah's apparent rise is partly a boundary change: Chaman was split off in 2021.)

## 10. Where to act first: the district priority list

Ranking 168 rural districts on recent out-of-school rate (two latest surveys pooled, 40%),
gender gap (20%), class-5 learning poverty (20%) and progress since the earliest surveys (20%)
puts **Balochistan and the ex-FATA districts of Khyber Pakhtunkhwa** at the top:
Killa Abdullah, Zhob, Sherani, Chagai, Hangu, Gwadar, F.R. Tank, F.R. Bannu, F.R. Kohat, Lehri,
Diamer. Full list with reasons: `outputs/multiyear/district_priority_list.csv`; method: `docs/MODEL.md` §4.

## 11. Data-comparability notes (shown on the dashboard)

- 2025 records almost no dropouts (0.4%) and unusually high reading levels for young children:
  its total out-of-school rate is comparable, its dropout split and learning levels are not.
- AJK and Gilgit-Baltistan are missing from 2025; urban samples vary by year → trends use rural, 5 regions.
- The 2025 parent file's education/age values contradict its labels and are not used.
