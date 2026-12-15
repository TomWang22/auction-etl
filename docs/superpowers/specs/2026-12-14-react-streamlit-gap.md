# React ↔ Streamlit dual-run gap list (2026-12-14)

All **20** Streamlit nav items have React routes. React is still a thin shell for most daily workflows.

## Critical (do next)

| Page | Missing in React |
|---|---|
| **Refresh marketplace sales** | Progress bars, marketplace cards, status banners, “What came in”, hover stacked charts, additions CSV export, and per-job JSON run-log download landed. Still missing: Streamlit’s advanced formatted CSV column picker. |
| **Review marketplace sales** | Filters, media/lot chips, lot media-mix note, Discogs editor, Insights charts, and filtered CSV export landed. Still missing: Streamlit title-based lot media rewrite for blank rows, lot-progress piles, admin Insights editor. |
| **Match new listings** | Preview/apply + Discogs seed search + pressing picker landed (Streamlit `auction_intake` contract). Still missing: Completeness Alerts / Cohort / Audit tabs. |
| **My collection** | Spend/shelf charts with hover + Acquisition paste-import into durable pending queue (dismiss/clear) landed. Still missing: headed Buyee/eBay sync, unmatched shelf landing + Discogs confirm (Streamlit Bring-in). |

## High

| Page | Missing |
|---|---|
| Check listing completeness | Evaluate metrics + Missing/Shortfalls/Unverified/Damage/record tabs landed. Deep links into Completeness Reference still Streamlit-only. |
| Sales by pressing | Artist alias collapse + tracked-only picker landed. Still missing: comparable filters, distribution/seller tabs |
| Refresh history & exports | Intake charts + job history + additions CSV + job JSON logs landed. Still missing: Streamlit advanced formatted CSV column picker |
| Pressing library / Guided / Normalize / Record maintenance | Write/admin workbenches (browse-only today) |

## Known data holes (not React regressions)

| Hole | Notes |
|---|---|
| Lots Media blank / PRINT / magazine | ~248 blank, ~74 PRINT, ~460 magazine among 3,125 bulk lots. Warehouse `bulk_lot` is set; React now labels them as lots. Streamlit still uses title regex to invent `LP_BULK_LOT` etc. for blanks — not fully ported. |
| Data quality 400/400 BLOCKED | `pressing_component_expectation` empty → `NOT_CONFIGURED`. Configure references; UI explains blockers. |
| Collection Unset / Unlabeled | Package + sale-type charts reflect warehouse gaps, same as Streamlit. |

## Medium / low

Artists metrics + refresh-from-here; Data quality filters; Completeness history detail; Scoring/Media rule editors; Home workflow strip.

## Nav icons

React nav now mirrors Streamlit `app/navigation.py` emoji role cues (🔎 Review, 🔄 Refresh, 💿 Collection, etc.).

## Suggested order

1. Finish Refresh (“What came in”) ✅
2. Review filters + piles ✅ (lot media display + quality mix note)
3. Match assignment APIs (partial)
4. Collection import + Spend (charts ✅; import still open)
5. Completeness evaluate + Sales filters
6. Keep admin write paths on Streamlit under dual-run
