# Collection stats, Sales charts, Review bottom editor

## Goals
1. My collection: LP/EP/artist/decade tallies and useful charts; scope to tracked artists.
2. Sales by pressing: Streamlit Pressing Analytics charts (scatter, distribution, activity); exclude untracked noise (e.g. Ricky Nelson).
3. Review marketplace sales: transplant edit/completeness UI under the grid (bottom dock), not a right-side panel.
4. Second stage: light frontend polish once behavior matches.

## Scope decisions
- Filter catalog/collection stats to **enabled tracked artists** when present; also drop obvious noise titles outside that scope.
- Reuse Streamlit service logic via FastAPI; React charts (no Altair).
- Review editor: bottom dock with identity + edition/completeness fields first; full scalar dump secondary.

## Review marketplace sales (added)
Streamlit under-table editor transplanted to React:
- Photos (listing + Discogs)
- **Look up on Discogs** pressing search (`/discogs/search` + `/discogs/apply`)
- Pressing identification (catalog, region, disc count, media)
- Edition & completeness with Streamlit menus: Obi (Japan only), Insert (incl. insert-only / pin-up), Poster/pin-up (hidden/locked when insert owns poster), rental / sticker / sealed

## Out of scope (for this pass)
- Full async Discogs job queue / cover ranking parity
- Dual-run Streamlit UI retirement
- Streamlit on :8502 still requires Yahoo login (same OIDC as :8501)
