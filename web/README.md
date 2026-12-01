# Web dashboard: out-of-school children & learning, Pakistan 2012-2025

**For:** provincial education planners (School Education Departments, district education
officers, NGO programme leads) deciding where to act first and on what.

**Files:** `index.html` (pages), `style.css` (look), `app.js` (charts and logic, no libraries),
`data/dashboard.js` (written by `11_export_dashboard_data.py`; aggregated figures only, no child records).

## Open it

```bash
python 11_export_dashboard_data.py      # after every pipeline run (reads PostgreSQL gold)
cd web && explorer.exe index.html; cd ..
```
Or double-click `index.html` in Windows Explorer (`\\wsl.localhost\<your Ubuntu name>\home\<you>\aser\web`).
It works offline; fonts fall back to the system font without internet.
Hosting (optional): the folder is static, so GitHub Pages or any web server can serve it as is.

## Pages and the decision each supports

| Page | Question | What is on it |
|---|---|---|
| Overview | Is it getting better, and for whom? | headline trend girls/boys/all with COVID-19 band; key figures and change since 2012; never-enrolled vs dropout; province × year table; findings written from the data. Population switch: rural 5 regions (like-for-like) / rural all regions / all areas |
| Where to act | Which districts first, and why? | district priority list: rank, tier, score with its four parts, main reason, out-of-school rate with 95% range, gender gap, progress, learning poverty, "verify" warning; filters, sort, search, CSV download / copy |
| Districts | How do districts compare this year? | ranked bars with 95% ranges; biggest changes since the previous survey (dumbbells, ⚠ = moved over 25 points); full table with girls, boys, gap, change, class-5 reading, priority tier |
| District profile | What does one district look like? | district vs province vs country over time; girls vs boys; age × gender; household conditions vs province; survey-by-survey table; data warnings. Open from any district row or dot |
| Girls & age | Girls, adolescents, never-enrolled or dropouts? | out-of-school rate by age, any year vs latest; gender gap by province; dropout share (COVID-19); girls 14-16 |
| What goes with it | Which household conditions go with being out of school? | rate by level of each factor (mother's education, electricity, toilet, TV, house type, ownership), girls separately; risk ratios for every survey; district scatter with correlation (click a dot) |
| Learning | Are children in school learning? | class-5 story reading, government vs private; reading and division by class; girls vs boys; province × year; caution years shaded |
| Live fieldwork | Is this year's fieldwork arriving and clean? | provisional children reported, out-of-school rate, quarantine rate and reasons, batch reconciliation, districts reporting |
| Data quality | Can I trust this? | 8 gates × 10 years (tap for detail), records set aside by reason, coverage by survey, comparability notes, definitions |

## Rules built into the page

- Trends default to **rural children in Balochistan, ICT, KP, Punjab and Sindh** (present every year).
- District rates are **rural**; districts with fewer than 300 children are hidden by default (selectable).
- Every rate on a district shows its **95% range**; volatile districts carry a **verify** warning.
- 2025 dropouts and 2023/2025 learning are marked as **not directly comparable**.
- Titles and findings are computed from the data, so they stay correct when the data changes.

## Change it

- Priority weights and thresholds: `config/schema_map.yaml` → `settings.priority`, then re-run steps 6, 7, 11.
- Colours and fonts: the variables at the top of `style.css` (`--girls`, `--boys`, `--band`, ...).
- Comparable regions: `CORE` in `11_export_dashboard_data.py`.
