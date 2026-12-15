# React ↔ Streamlit dual-run gap list (2026-12-14)

All **20** Streamlit nav items have React routes. React is still a thin shell for most daily workflows.

## Critical (do next)

| Page | Missing in React |
|---|---|
| **Refresh marketplace sales** | Progress bars, marketplace cards, status banners, “What came in”, hover stacked charts, additions CSV export, and per-job JSON run-log download landed. Still missing: Streamlit’s advanced formatted CSV column picker. |
| **Review marketplace sales** | Filters, media/lot chips, lot media-mix note, title-inferred lot Media, Discogs editor, Insights charts, and filtered CSV export landed. Still missing: lot-progress piles, admin Insights editor. |
| **Match new listings** | Queue + Discogs + Completeness Alerts / Cohort Reporting / Assignment Audit tabs landed. |
| **My collection** | Spend/shelf charts, Acquisition paste-import, classify pending, land ready matches onto purchased marks landed. Still missing: headed Buyee/eBay sync, unmatched Discogs shelf landing (`new_copy` / catalog picks). |

## High

| Page | Missing |
|---|---|
| Check listing completeness | Evaluate metrics + Missing/Shortfalls/Unverified/Damage/record tabs landed. Deep links into Completeness Reference still Streamlit-only. |
| Sales by pressing | Artist alias collapse + tracked-only picker + history/distribution/activity/summary/sales tabs landed. Still missing: comparable seller/marketplace multiselect filters |
| Refresh history & exports | Intake charts + job history + additions CSV + job JSON logs landed. Still missing: Streamlit advanced formatted CSV column picker |
| Pressing library / Guided / Normalize / Record maintenance | Write/admin workbenches (browse-only today) |

## Known data holes (not React regressions)

| Hole | Notes |
|---|---|
| Lots Media blank / PRINT / magazine | Warehouse bulk flags + title classifier now label lots; paper lots remain expected. |
| Data quality 400/400 BLOCKED | `pressing_component_expectation` empty → `NOT_CONFIGURED`. Configure references; UI explains blockers. |
| Collection Unset / Unlabeled | Package + sale-type charts reflect warehouse gaps, same as Streamlit. |

## Medium / low

Artists metrics + refresh-from-here; Data quality filters; Completeness history detail; Scoring/Media rule editors; Home workflow strip.

## Nav icons

React nav now mirrors Streamlit `app/navigation.py` emoji role cues (🔎 Review, 🔄 Refresh, 💿 Collection, etc.).

## Suggested order

1. Finish Refresh (“What came in”) ✅
2. Review filters + piles ✅
3. Match assignment + alert/cohort/audit tabs ✅
4. Collection import + land ready ✅ (Discogs new_copy still Streamlit)
5. Completeness deep links + Sales comparable filters
6. Keep admin write paths on Streamlit under dual-run
