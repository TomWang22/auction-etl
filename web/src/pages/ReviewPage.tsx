import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import DataGrid from '../components/DataGrid'
import DataView from '../components/DataView'
import ReviewEditor from '../components/ReviewEditor'
import Tabs from '../components/Tabs'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { reviewColumnDefs } from '../lib/reviewColumns'
import { extractRows } from '../lib/rows'

const TABS = [
  { id: 'recent', label: 'Recent' },
  { id: 'history', label: 'History' },
  { id: 'pressing_groups', label: 'Pressing groups' },
  { id: 'data_status', label: 'Data status' },
  { id: 'insights', label: 'Insights' },
] as const
type TabId = (typeof TABS)[number]['id']

const MARKETPLACES = [
  { id: '', label: 'All marketplaces' },
  { id: 'yahoo_auction', label: 'Yahoo Auctions' },
  { id: 'yahoo_fleamarket', label: 'Yahoo フリマ' },
  { id: 'ebay', label: 'eBay' },
  { id: 'gripsweat', label: 'Gripsweat' },
] as const

const IDENTITY_PILES = [
  { id: 'all', label: 'All' },
  { id: 'matched', label: 'Matched' },
  { id: 'need_decision', label: 'Need a decision' },
  { id: 'unmatched', label: 'Unmatched' },
  { id: 'lots', label: 'Lots' },
] as const

const MEDIA_GROUPS = [
  { id: 'All music', label: 'All music' },
  { id: 'LP', label: 'LP' },
  { id: 'CD', label: 'CD' },
  { id: 'Cassette', label: 'Cassette' },
  { id: '7"', label: '7"' },
  { id: 'Lots', label: 'Lots' },
  { id: 'Magazines', label: 'Magazines' },
  { id: 'Everything', label: 'Everything' },
] as const

const LOT_FORMATS = [
  { id: 'All', label: 'All' },
  { id: 'LP', label: 'LP' },
  { id: 'Cassette', label: 'Cassette' },
  { id: 'CD', label: 'CD' },
  { id: 'EP', label: 'EP' },
  { id: 'Magazine', label: 'Magazine' },
  { id: 'Mixed', label: 'Mixed' },
] as const

const PAGE_SIZE_OPTIONS = [50, 100, 250] as const

type FacetPayload = {
  media_groups?: Record<string, number>
  identity_piles?: Record<string, number>
  lot_formats?: Record<string, number>
}

const PRICE_BASES = [
  'USD normalized total',
  'Local total',
  'USD hammer before tax',
  'Local hammer before tax',
] as const

export default function ReviewPage() {
  const [tab, setTab] = useState<TabId>('recent')
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [marketplace, setMarketplace] = useState('')
  const [seller, setSeller] = useState('')
  const [sellerQuery, setSellerQuery] = useState('')
  const [recentOnly, setRecentOnly] = useState(false)
  const [filterDates, setFilterDates] = useState(false)
  const [activityFrom, setActivityFrom] = useState('')
  const [activityThrough, setActivityThrough] = useState('')
  const [verdict, setVerdict] = useState('all')
  const [scene, setScene] = useState('Main records')
  const [mediaType, setMediaType] = useState('all')
  const [mediaGroup, setMediaGroup] = useState<(typeof MEDIA_GROUPS)[number]['id']>('All music')
  const [lotFormat, setLotFormat] = useState<(typeof LOT_FORMATS)[number]['id']>('All')
  const [purchase, setPurchase] = useState('all')
  const [saleType, setSaleType] = useState('all')
  const [enablePrice, setEnablePrice] = useState(false)
  const [priceBasis, setPriceBasis] = useState<(typeof PRICE_BASES)[number]>('USD normalized total')
  const [minPrice, setMinPrice] = useState(0)
  const [maxPrice, setMaxPrice] = useState(0)
  const [pageSize, setPageSize] = useState<(typeof PAGE_SIZE_OPTIONS)[number]>(100)
  const [identityPile, setIdentityPile] = useState<(typeof IDENTITY_PILES)[number]['id']>('all')
  const [offset, setOffset] = useState(0)
  const [payload, setPayload] = useState<unknown>(null)
  const [facets, setFacets] = useState<FacetPayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState<{ marketplace: string; listingId: string } | null>(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson(
      `/api/review/listings${qs({
        limit: pageSize,
        offset,
        tab,
        q: query,
        marketplace,
        identity_pile: identityPile,
        seller: sellerQuery,
        media_type: mediaType === 'all' ? '' : mediaType,
        media_group: mediaGroup,
        lot_format: mediaGroup === 'Lots' && lotFormat !== 'All' ? lotFormat : '',
        sale_type: saleType === 'all' ? '' : saleType,
        verdict: verdict === 'all' ? '' : verdict,
        purchase: purchase === 'all' ? '' : purchase,
        recent_only: recentOnly,
        activity_from: filterDates ? activityFrom : '',
        activity_through: filterDates ? activityThrough : '',
        enable_price: enablePrice,
        price_basis: priceBasis,
        min_price: enablePrice ? minPrice : undefined,
        max_price: enablePrice && maxPrice > 0 ? maxPrice : undefined,
      })}`,
    )
      .then((d) => !cancelled && setPayload(d))
      .catch((e: Error) => !cancelled && (setPayload(null), setError(e.message)))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [
    tab,
    query,
    offset,
    reloadKey,
    marketplace,
    identityPile,
    sellerQuery,
    mediaType,
    mediaGroup,
    lotFormat,
    saleType,
    verdict,
    purchase,
    recentOnly,
    filterDates,
    activityFrom,
    activityThrough,
    enablePrice,
    priceBasis,
    minPrice,
    maxPrice,
    pageSize,
  ])

  useEffect(() => {
    let cancelled = false
    fetchJson(
      `/api/review/facets${qs({
        tab,
        q: query,
        marketplace,
        seller: sellerQuery,
        media_group: mediaGroup,
        sale_type: saleType === 'all' ? '' : saleType,
        verdict: verdict === 'all' ? '' : verdict,
        purchase: purchase === 'all' ? '' : purchase,
        recent_only: recentOnly,
        activity_from: filterDates ? activityFrom : '',
        activity_through: filterDates ? activityThrough : '',
      })}`,
    )
      .then((d) => !cancelled && setFacets(d as FacetPayload))
      .catch(() => !cancelled && setFacets(null))
    return () => {
      cancelled = true
    }
  }, [
    tab,
    query,
    marketplace,
    sellerQuery,
    mediaGroup,
    saleType,
    verdict,
    purchase,
    recentOnly,
    filterDates,
    activityFrom,
    activityThrough,
    reloadKey,
  ])

  const { rows, total } = extractRows(payload)
  const gridTab = rows.length > 0 || tab === 'recent' || tab === 'history'

  function changeTab(t: TabId) {
    setTab(t)
    setOffset(0)
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    setOffset(0)
    setQuery(q.trim())
    setSellerQuery(seller.trim())
  }

  function openRow(r: Row) {
    const marketplaceValue = r.marketplace
    const listingId = r.listing_id
    if (marketplaceValue != null && listingId != null) {
      setSelected({ marketplace: String(marketplaceValue), listingId: String(listingId) })
    }
  }

  function applyIdentityPile(pile: (typeof IDENTITY_PILES)[number]['id']) {
    setIdentityPile(pile)
    setOffset(0)
    if (pile === 'lots') {
      setMediaGroup('Lots')
      setLotFormat('All')
    } else if (mediaGroup === 'Lots') {
      setMediaGroup('All music')
      setLotFormat('All')
    }
  }

  function applyMediaGroup(group: (typeof MEDIA_GROUPS)[number]['id']) {
    setMediaGroup(group)
    setOffset(0)
    setLotFormat('All')
    if (group === 'Lots') {
      setIdentityPile('lots')
      setMediaType('all')
    } else if (identityPile === 'lots') {
      setIdentityPile('all')
    }
  }

  function applyLotFormat(kind: (typeof LOT_FORMATS)[number]['id']) {
    setLotFormat(kind)
    setOffset(0)
  }

  function formatCount(value: number | undefined) {
    if (value == null) return '—'
    return value.toLocaleString()
  }

  const mediaCounts = facets?.media_groups || {}
  const identityCounts = facets?.identity_piles || {}
  const lotFormatCounts = facets?.lot_formats || {}
  const matched = identityCounts.matched || 0
  const needDecision = identityCounts.need_decision || 0
  const unmatched = identityCounts.unmatched || 0
  const lotsCount = identityCounts.lots || 0
  const musicTotal = matched + needDecision + unmatched
  const mixCaption =
    musicTotal <= 0 && lotsCount <= 0
      ? 'No listings in this view.'
      : musicTotal <= 0
        ? `${formatCount(lotsCount)} bulk lots ready for review`
        : [
            `${formatCount(matched)} matched (${Math.round((matched * 100) / musicTotal)}%)`,
            `${formatCount(needDecision)} need a decision (${Math.round((needDecision * 100) / musicTotal)}%)`,
            `${formatCount(unmatched)} unmatched (${Math.round((unmatched * 100) / musicTotal)}%)`,
            lotsCount ? `${formatCount(lotsCount)} lots parked` : '',
          ]
            .filter(Boolean)
            .join(' · ')

  const from = rows.length ? offset + 1 : 0
  const to = offset + rows.length

  return (
    <div className="page review-page">
      <header className="page-head">
        <h1>Review marketplace sales</h1>
        <p className="muted">
          Find a sale, then open it to check the price, the pressing, and your notes. Classify by
          media first (LP / CD / Cassette / 7″ / Lots), then click a pile to filter the table.
        </p>
      </header>

      <section className="review-classify" aria-label="Media and identity breakdown">
        <p className="muted small review-classify-hint">
          Classify this view, then click a pile to filter the listings table
        </p>
        <div className="pill-row" role="tablist" aria-label="Media group">
          {MEDIA_GROUPS.map((group) => (
            <button
              key={group.id}
              type="button"
              className={group.id === mediaGroup ? 'pill active' : 'pill'}
              onClick={() => applyMediaGroup(group.id)}
            >
              {group.label}
              <span className="pill-count">{formatCount(mediaCounts[group.id])}</span>
            </button>
          ))}
        </div>
        {mediaGroup === 'Lots' && (
          <div className="pill-row" role="tablist" aria-label="Lot format">
            {LOT_FORMATS.map((kind) => (
              <button
                key={kind.id}
                type="button"
                className={kind.id === lotFormat ? 'pill active' : 'pill'}
                onClick={() => applyLotFormat(kind.id)}
              >
                {kind.label}
                <span className="pill-count">{formatCount(lotFormatCounts[kind.id])}</span>
              </button>
            ))}
          </div>
        )}
        <div className="identity-pile-grid" role="tablist" aria-label="Identity pile">
          {IDENTITY_PILES.map((pile) => {
            const count =
              pile.id === 'all'
                ? mediaGroup === 'Lots'
                  ? lotsCount
                  : musicTotal || identityCounts.all
                : identityCounts[pile.id]
            const showing = pile.id === identityPile
            return (
              <button
                key={pile.id}
                type="button"
                className={showing ? 'identity-pile-card active' : 'identity-pile-card'}
                onClick={() => applyIdentityPile(pile.id)}
                disabled={showing}
              >
                <strong>{formatCount(count)}</strong>
                <span>{pile.label}</span>
                {showing && <em>In the table</em>}
              </button>
            )
          })}
        </div>
        <p className="muted small">{mixCaption}</p>
      </section>

      <div className="review-with-filters">
        <aside className="review-filters" aria-label="Find listings">
          <h2>Find listings</h2>
          <form className="filter-form" onSubmit={submit}>
            <label className="field">
              <span>Marketplace</span>
              <select
                value={marketplace}
                onChange={(e) => {
                  setMarketplace(e.target.value)
                  setOffset(0)
                }}
              >
                {MARKETPLACES.map((item) => (
                  <option key={item.id || 'all'} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Search</span>
              <input
                type="search"
                placeholder="Title, ID, matrix, seller, artist"
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Seller</span>
              <input value={seller} onChange={(e) => setSeller(e.target.value)} />
            </label>
            <label className="check-row">
              <input
                type="checkbox"
                checked={recentOnly}
                onChange={(e) => {
                  setRecentOnly(e.target.checked)
                  setOffset(0)
                }}
              />
              <span>Recently added only</span>
            </label>
            <label className="check-row">
              <input
                type="checkbox"
                checked={filterDates}
                onChange={(e) => {
                  setFilterDates(e.target.checked)
                  setOffset(0)
                }}
              />
              <span>Limit by activity date</span>
            </label>
            {filterDates && (
              <div className="filter-pair">
                <label className="field">
                  <span>Activity from</span>
                  <input
                    type="date"
                    value={activityFrom}
                    onChange={(e) => {
                      setActivityFrom(e.target.value)
                      setOffset(0)
                    }}
                  />
                </label>
                <label className="field">
                  <span>Activity through</span>
                  <input
                    type="date"
                    value={activityThrough}
                    onChange={(e) => {
                      setActivityThrough(e.target.value)
                      setOffset(0)
                    }}
                  />
                </label>
              </div>
            )}
            <label className="field">
              <span>Review status</span>
              <select
                value={verdict}
                onChange={(e) => {
                  setVerdict(e.target.value)
                  setOffset(0)
                }}
              >
                <option value="all">all</option>
                <option value="buy">buy</option>
                <option value="pass">pass</option>
                <option value="watch">watch</option>
                <option value="hold">hold</option>
              </select>
            </label>
            <label className="field">
              <span>Collection scene</span>
              <select
                value={scene}
                onChange={(e) => {
                  const next = e.target.value
                  setScene(next)
                  setOffset(0)
                  if (next === 'Magazines') applyMediaGroup('Magazines')
                  else if (next === 'Main records' && mediaGroup === 'Magazines') {
                    applyMediaGroup('All music')
                  } else if (next === 'All listings') {
                    applyMediaGroup('Everything')
                  }
                }}
              >
                <option>Main records</option>
                <option>Magazines</option>
                <option>Prints &amp; photobooks</option>
                <option>All listings</option>
              </select>
            </label>
            <label className="field">
              <span>Media type</span>
              <select
                value={mediaType}
                onChange={(e) => {
                  setMediaType(e.target.value)
                  setOffset(0)
                }}
              >
                <option value="all">all</option>
                <option value="LP">LP</option>
                <option value="CD">CD</option>
                <option value="Cassette">Cassette</option>
                <option value="EP">EP</option>
                <option value="BULK_LOT">Bulk lot</option>
              </select>
            </label>
            <label className="field">
              <span>Collection status</span>
              <select
                value={purchase}
                onChange={(e) => {
                  setPurchase(e.target.value)
                  setOffset(0)
                }}
              >
                <option value="all">all</option>
                <option value="In collection">In collection</option>
                <option value="Not in collection">Not in collection</option>
              </select>
            </label>
            <label className="field">
              <span>Sale type</span>
              <select
                value={saleType}
                onChange={(e) => {
                  setSaleType(e.target.value)
                  setOffset(0)
                }}
              >
                <option value="all">all</option>
                <option value="AUCTION">Auction</option>
                <option value="FIXED">Fixed</option>
                <option value="OFFER">Offer</option>
                <option value="BUY_IT_NOW">Buy it now</option>
              </select>
            </label>
            <hr className="filter-rule" />
            <label className="check-row">
              <input
                type="checkbox"
                checked={enablePrice}
                onChange={(e) => {
                  setEnablePrice(e.target.checked)
                  setOffset(0)
                }}
              />
              <span>Filter by price</span>
            </label>
            <label className="field">
              <span>Price basis</span>
              <select
                value={priceBasis}
                disabled={!enablePrice}
                onChange={(e) => setPriceBasis(e.target.value as (typeof PRICE_BASES)[number])}
              >
                {PRICE_BASES.map((basis) => (
                  <option key={basis} value={basis}>
                    {basis}
                  </option>
                ))}
              </select>
            </label>
            {enablePrice && (
              <div className="filter-pair">
                <label className="field">
                  <span>Minimum</span>
                  <input
                    type="number"
                    min={0}
                    step={1}
                    value={minPrice}
                    onChange={(e) => setMinPrice(Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  <span>Maximum</span>
                  <input
                    type="number"
                    min={0}
                    step={1}
                    value={maxPrice}
                    onChange={(e) => setMaxPrice(Number(e.target.value))}
                  />
                </label>
              </div>
            )}
            <label className="field">
              <span>Rows per page</span>
              <select
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number(e.target.value) as (typeof PAGE_SIZE_OPTIONS)[number])
                  setOffset(0)
                }}
              >
                {PAGE_SIZE_OPTIONS.map((size) => (
                  <option key={size} value={size}>
                    {size}
                  </option>
                ))}
              </select>
            </label>
            <div className="toolbar">
              <button className="btn primary" type="submit">
                Apply
              </button>
              <button
                className="btn"
                type="button"
                onClick={() => {
                  setOffset(0)
                  setReloadKey((k) => k + 1)
                }}
              >
                Reload data
              </button>
            </div>
          </form>
        </aside>

        <div className="review-main">
          <Tabs tabs={[...TABS]} active={tab} onChange={changeTab} />
          <div className="toolbar">
            <div className="spacer" />
            <span className="muted small">
              {loading
                ? 'Loading…'
                : rows.length
                  ? `${from}–${to}${total != null ? ` of ${total}` : ''}`
                  : 'No rows'}
            </span>
            <button
              className="btn"
              type="button"
              disabled={offset === 0 || loading}
              onClick={() => setOffset(Math.max(0, offset - pageSize))}
            >
              Prev
            </button>
            <button
              className="btn"
              type="button"
              disabled={loading || rows.length < pageSize || (total != null && to >= total)}
              onClick={() => setOffset(offset + pageSize)}
            >
              Next
            </button>
          </div>
          {error && <p className="error">{error}</p>}

          <div className="review-stack">
            <div className="review-grid">
              {gridTab && !error ? (
                <DataGrid
                  rows={rows}
                  columns={reviewColumnDefs(rows)}
                  height={selected ? 340 : 'calc(100vh - 300px)'}
                  onRowClick={openRow}
                />
              ) : (
                payload != null && <DataView payload={payload} />
              )}
            </div>
            {selected && (
              <ReviewEditor
                marketplace={selected.marketplace}
                listingId={selected.listingId}
                onSaved={() => setReloadKey((k) => k + 1)}
                onClose={() => setSelected(null)}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
