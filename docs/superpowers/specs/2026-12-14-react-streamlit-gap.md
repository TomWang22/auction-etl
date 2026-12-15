# React ↔ Streamlit dual-run gap list (2026-12-14)

All **20** Streamlit nav items have React routes. React is still a thin shell for most daily workflows.

## Critical (do next)

| Page | Missing in React |
|---|---|
| **Refresh marketplace sales** | Progress bars, marketplace cards, status banners, and “What came in” (week metrics / stacked marketplace-by-day chart / platform breakdown / window pills / additions table) landed. Still missing: advanced run log download. |
| **Review marketplace sales** | Find-listings sidebar, media chips with live counts, lot-format chips, identity pile cards, bottom Discogs + completeness editor landed. Still missing: export, richer History/Insights UIs, lot-progress piles. |
| **Match new listings** | Preview/apply + Discogs seed search + pressing picker landed (Streamlit `auction_intake` contract). Still missing: Completeness Alerts / Cohort / Audit tabs. |
| **My collection** | Import Buyee/eBay/Record City, pending confirm, spend charts (not raw JSON), shelf edit/Discogs. |

## High

| Page | Missing |
|---|---|
| Check listing completeness | Evaluate metrics + Missing/Shortfalls/Unverified/Damage/record tabs landed. Deep links into Completeness Reference still Streamlit-only. |
| Sales by pressing | Comparable filters, distribution/seller tabs |
| Refresh history & exports | Intake charts + job history landed. Still missing: browse & export CSV tooling |
| Pressing library / Guided / Normalize / Record maintenance | Write/admin workbenches (browse-only today) |

## Medium / low

Artists metrics + refresh-from-here; Data quality filters; Completeness history detail; Scoring/Media rule editors; Home workflow strip.

## Nav icons

React nav now mirrors Streamlit `app/navigation.py` emoji role cues (🔎 Review, 🔄 Refresh, 💿 Collection, etc.).

## Suggested order

1. Finish Refresh (“What came in”)
2. Review filters + piles
3. Match assignment APIs
4. Collection import + Spend
5. Completeness evaluate + Sales filters
6. Keep admin write paths on Streamlit under dual-run
