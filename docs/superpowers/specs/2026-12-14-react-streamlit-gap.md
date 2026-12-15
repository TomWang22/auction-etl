# React ↔ Streamlit dual-run gap list (2026-12-14)

All **20** Streamlit nav items have React routes. React is still a thin shell for most daily workflows.

## Critical (do next)

| Page | Missing in React |
|---|---|
| **Refresh marketplace sales** | Progress bars, marketplace cards, status banners, and “What came in” (week metrics / stacked marketplace-by-day chart with hover breakdown / platform breakdown / window pills / additions table) landed. Still missing: advanced run log download. |
| **Review marketplace sales** | Find-listings sidebar, media chips with live counts, lot-format chips, lot media-mix note, identity pile cards, bottom Discogs + completeness editor landed. Lot Media column now shows lot-aware labels (LP lot / Bulk lot / Print lot). Still missing: export, richer History/Insights UIs, Streamlit title-based lot media rewrite for blank rows, lot-progress piles. |
| **Match new listings** | Preview/apply + Discogs seed search + pressing picker landed (Streamlit `auction_intake` contract). Still missing: Completeness Alerts / Cohort / Audit tabs. |
| **My collection** | Spend/shelf charts with hover landed. Still missing: Import Buyee/eBay/Record City, pending confirm, shelf edit/Discogs. |

## High

| Page | Missing |
|---|---|
| Check listing completeness | Evaluate metrics + Missing/Shortfalls/Unverified/Damage/record tabs landed. Deep links into Completeness Reference still Streamlit-only. |
| Sales by pressing | Artist alias collapse + tracked-only picker landed. Still missing: comparable filters, distribution/seller tabs |
| Refresh history & exports | Intake charts + job history landed. Still missing: browse & export CSV tooling |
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
