# React ↔ Streamlit dual-run gap list (2026-12-14)

All **20** Streamlit nav items have React routes. React is still a thin shell for most daily workflows.

## Critical (do next)

| Page | Missing in React |
|---|---|
| **Refresh marketplace sales** | Progress bars, marketplace cards, status banners, “What came in”, hover stacked charts, additions CSV export, per-job JSON run-log download, and admin warehouse report (presets + column picker + format chrome) landed. |
| **Review marketplace sales** | Filters, media/lot chips, lot media-mix note, title-inferred lot Media, lot-progress piles (All/Not done/Processed), Discogs editor, Insights charts, and filtered CSV export landed. Admin Insights curator (5-tab Streamlit workbench) still Streamlit-only. |
| **Match new listings** | Queue + Discogs + Completeness Alerts / Cohort Reporting / Assignment Audit tabs landed. |
| **My collection** | Spend/shelf charts, Acquisition paste-import, classify/land ready + `new_copy` owned_copy landing, headed Buyee/eBay sync, and multi-pressing Discogs pick landing. |

## High

| Page | Missing |
|---|---|
| Check listing completeness | Evaluate metrics + Missing/Shortfalls/Unverified/Damage/record tabs + deep links into Completeness Reference (`?pressing_id=`) and Completeness History landed. |
| Sales by pressing | Artist alias collapse + tracked-only picker + history/distribution/activity/summary/sales tabs + marketplace/seller comparable filters landed. |
| Refresh history & exports | Intake charts + job history + additions CSV + job JSON logs + admin warehouse report (presets + column picker + format chrome) landed. |
| Pressing library / Guided / Normalize / Record maintenance | Edit pressing contents preview/apply + Record restore landed (system-admin). Scoring activate/deactivate + Media profile preview/apply landed. Guided / Normalize workbook apply still Streamlit-only. |

## Known data holes (not React regressions)

| Hole | Notes |
|---|---|
| Lots Media blank / PRINT / magazine | Warehouse bulk flags + title classifier now label lots; paper lots remain expected. |
| Data quality 400/400 BLOCKED | `pressing_component_expectation` empty → `NOT_CONFIGURED`. Configure references; UI explains blockers. |
| Collection Unset / Unlabeled | Package + sale-type charts reflect warehouse gaps, same as Streamlit. |

## Medium / low

Artists metrics + refresh-from-here ✅; Data quality filters ✅; Completeness history current-derived + timeline ✅; Home workflow strip ✅; Scoring activate/deactivate ✅; Media profile preview/apply ✅; Record restore ✅. Remaining: Insights admin curator, Guided/Normalize workbook apply.

## Nav icons

React nav now mirrors Streamlit `app/navigation.py` emoji role cues (🔎 Review, 🔄 Refresh, 💿 Collection, etc.).

## Suggested order

1. Finish Refresh (“What came in”) ✅
2. Review filters + piles ✅
3. Match assignment + alert/cohort/audit tabs ✅
4. Collection import + land ready / unambiguous new_copy ✅
5. Headed sync + multi-pressing picks ✅
6. Completeness deep links into Reference ✅
7. Pressing contents preview/apply ✅ — keep Guided/Normalize/Record admin on Streamlit for now
