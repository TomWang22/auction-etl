import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import BarChart from '../components/BarChart'
import type { BarDatum } from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import InsightsCurator from '../components/InsightsCurator'
import ReviewEditor from '../components/ReviewEditor'
import ScrapingModalityLegend from '../components/ScrapingModalityLegend'
import Tabs from '../components/Tabs'
import { ApiError, fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { reviewColumnDefs } from '../lib/reviewColumns'
import {
  buildSaveNotice,
  listingKey,
  listingKeyFromRow,
  nextOpenListing,
  openKeysAfterSave,
  parseListingKey,
  type AdvanceDirection,
  type SaveNoticeOpts,
} from '../lib/reviewNav'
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
  { id: 'need_decision', label: 'Confirm Discogs' },
  { id: 'unmatched', label: 'Pick Discogs' },
  { id: 'lots', label: 'Lots' },
] as const

const LOT_PROGRESS_PILES = [
  { id: 'all', label: 'All lots' },
  { id: 'not_done', label: 'Not done' },
  { id: 'processed', label: 'Processed' },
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
  lot_quality?: Record<string, number>
  lot_progress?: Record<string, number>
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
  const [lotProgress, setLotProgress] = useState<(typeof LOT_PROGRESS_PILES)[number]['id']>('all')
  const [offset, setOffset] = useState(0)
  const [payload, setPayload] = useState<unknown>(null)
  const [facets, setFacets] = useState<FacetPayload | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState<{ marketplace: string; listingId: string } | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [filtersOpen, setFiltersOpen] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [exportNote, setExportNote] = useState<string | null>(null)
  const [toast, setToast] = useState<{ id: number; text: string; leaving: boolean } | null>(null)

  const filterParams = useMemo(
    () => ({
      tab,
      q: query,
      marketplace,
      identity_pile: mediaGroup === 'Lots' ? 'all' : identityPile,
      seller: sellerQuery,
      media_type: mediaType === 'all' ? '' : mediaType,
      media_group: mediaGroup,
      lot_format: mediaGroup === 'Lots' && lotFormat !== 'All' ? lotFormat : '',
      lot_progress: mediaGroup === 'Lots' && lotProgress !== 'all' ? lotProgress : '',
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
    }),
    [
      tab,
      query,
      marketplace,
      identityPile,
      lotProgress,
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
    ],
  )

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson(
      `/api/review/listings${qs({
        limit: pageSize,
        offset,
        ...filterParams,
      })}`,
    )
      .then((d) => !cancelled && setPayload(d))
      .catch((e: Error) => !cancelled && (setPayload(null), setError(e.message)))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [filterParams, offset, pageSize, reloadKey])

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

  useEffect(() => {
    if (!toast || toast.leaving) return
    const fadeTimer = window.setTimeout(() => {
      setToast((current) => (current && current.id === toast.id ? { ...current, leaving: true } : current))
    }, 3200)
    const clearTimer = window.setTimeout(() => {
      setToast((current) => (current && current.id === toast.id ? null : current))
    }, 3900)
    return () => {
      window.clearTimeout(fadeTimer)
      window.clearTimeout(clearTimer)
    }
  }, [toast])

  async function exportCsv() {
    setExporting(true)
    setExportNote(null)
    try {
      const res = await fetch(`/api/review/export.csv${qs(filterParams)}`, {
        credentials: 'include',
        headers: { Accept: 'text/csv' },
      })
      if (!res.ok) {
        let detail = res.statusText
        try {
          const body = await res.json()
          detail = typeof body?.detail === 'string' ? body.detail : detail
        } catch {
          /* ignore */
        }
        throw new ApiError(res.status, detail || `HTTP ${res.status}`)
      }
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = 'review-listings.csv'
      anchor.click()
      URL.revokeObjectURL(url)
      const exported = res.headers.get('X-Export-Rows')
      const totalHeader = res.headers.get('X-Export-Total')
      setExportNote(
        exported && totalHeader
          ? `Exported ${Number(exported).toLocaleString()} of ${Number(totalHeader).toLocaleString()} matching rows`
          : 'Export downloaded',
      )
    } catch (e) {
      setExportNote(e instanceof Error ? e.message : 'Export failed')
    } finally {
      setExporting(false)
    }
  }

  const insightBars = useMemo(() => {
    const byMarketplace = new Map<string, number>()
    const byMedia = new Map<string, number>()
    const byStatus = new Map<string, number>()
    for (const row of rows) {
      const mp = String(row.marketplace || 'unknown')
      byMarketplace.set(mp, (byMarketplace.get(mp) || 0) + 1)
      const media = String(row.media_type || 'Unset')
      byMedia.set(media, (byMedia.get(media) || 0) + 1)
      const status = String(row.identity_status || 'unmatched')
      byStatus.set(status, (byStatus.get(status) || 0) + 1)
    }
    const toBars = (map: Map<string, number>): BarDatum[] =>
      [...map.entries()]
        .sort((a, b) => b[1] - a[1])
        .slice(0, 12)
        .map(([label, value]) => ({ label, value }))
    return {
      marketplaces: toBars(byMarketplace),
      media: toBars(byMedia),
      status: toBars(byStatus),
    }
  }, [rows])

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

  function advanceAfterSave(
    fromMarketplace: string,
    fromListingId: string,
  ): AdvanceDirection {
    const from = listingKey(fromMarketplace, fromListingId)
    const ordered = rows.map(listingKeyFromRow)
    const currentKey = ordered.includes(from)
      ? from
      : listingKeyFromRow(
          rows.find(
            (row) =>
              String(row.listing_id) === String(fromListingId) &&
              String(row.marketplace || '')
                .trim()
                .toLowerCase() === String(fromMarketplace || '').trim().toLowerCase(),
          ) || {},
        )
    if (!currentKey || currentKey === ':' || !ordered.includes(currentKey)) return null

    const remaining = openKeysAfterSave(rows, currentKey)
    const neighbor = nextOpenListing(ordered, currentKey, remaining)
    if (!neighbor) return null

    const fromIndex = ordered.indexOf(currentKey)
    const neighborIndex = ordered.indexOf(neighbor)
    const moved: AdvanceDirection =
      neighborIndex > fromIndex ? 'below' : neighborIndex < fromIndex ? 'above' : null

    const inPage = rows.find((row) => listingKeyFromRow(row) === neighbor)
    if (inPage) {
      setSelected({
        marketplace: String(inPage.marketplace),
        listingId: String(inPage.listing_id),
      })
      return moved
    }
    const parsed = parseListingKey(neighbor)
    if (parsed) setSelected(parsed)
    return moved
  }

  function handleSaved(opts?: SaveNoticeOpts) {
    let moved: AdvanceDirection = null
    if (opts?.advance) {
      const marketplace = opts.marketplace || selected?.marketplace
      const listingId = opts.listingId || selected?.listingId
      if (marketplace && listingId) {
        moved = advanceAfterSave(marketplace, listingId)
      }
    }
    setToast({ id: Date.now(), text: buildSaveNotice(opts || {}, moved), leaving: false })
    setReloadKey((k) => k + 1)
  }

  const selectedRowId = selected
    ? listingKey(selected.marketplace, selected.listingId)
    : null

  function applyIdentityPile(pile: (typeof IDENTITY_PILES)[number]['id']) {
    setIdentityPile(pile)
    setOffset(0)
    if (pile === 'lots') {
      setMediaGroup('Lots')
      setLotFormat('All')
      setLotProgress('all')
    } else if (mediaGroup === 'Lots') {
      setMediaGroup('All music')
      setLotFormat('All')
      setLotProgress('all')
    }
  }

  function applyLotProgress(pile: (typeof LOT_PROGRESS_PILES)[number]['id']) {
    setLotProgress(pile)
    setOffset(0)
  }

  function applyMediaGroup(group: (typeof MEDIA_GROUPS)[number]['id']) {
    setMediaGroup(group)
    setOffset(0)
    setLotFormat('All')
    setLotProgress('all')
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
    if (value == null) return ''
    return value.toLocaleString()
  }

  const mediaCounts = facets?.media_groups || {}
  const identityCounts = facets?.identity_piles || {}
  const lotFormatCounts = facets?.lot_formats || {}
  const lotQuality = facets?.lot_quality || {}
  const lotProgressCounts = facets?.lot_progress || {}
  const matched = identityCounts.matched ?? undefined
  const needDecision = identityCounts.need_decision ?? undefined
  const unmatched = identityCounts.unmatched ?? undefined
  const lotsCount = identityCounts.lots ?? undefined
  const hasFacetCounts = facets != null
  const musicTotal =
    hasFacetCounts && matched != null && needDecision != null && unmatched != null
      ? matched + needDecision + unmatched
      : undefined
  const mixCaption =
    mediaGroup === 'Lots'
      ? lotProgress === 'all'
        ? 'Not done is still missing a media type, a piece count, a condition, or a verdict. ✓ means those four are filled.'
        : `Listings table is showing ${lotProgress === 'not_done' ? 'not done' : 'processed'} lots.`
      : !hasFacetCounts
        ? total != null
          ? `${total.toLocaleString()} listings in this view`
          : 'Loading counts…'
        : musicTotal != null && musicTotal <= 0 && (lotsCount || 0) <= 0
          ? total != null && total > 0
            ? `${total.toLocaleString()} listings in this view`
            : 'No listings in this view.'
          : musicTotal != null && musicTotal <= 0
            ? `${formatCount(lotsCount)} bulk lots ready for review`
            : [
                matched != null
                  ? `${formatCount(matched)} matched (${Math.round((matched * 100) / (musicTotal || 1))}%)`
                  : '',
                needDecision != null
                  ? `${formatCount(needDecision)} confirm Discogs (${Math.round((needDecision * 100) / (musicTotal || 1))}%)`
                  : '',
                unmatched != null
                  ? `${formatCount(unmatched)} pick Discogs (${Math.round((unmatched * 100) / (musicTotal || 1))}%)`
                  : '',
                lotsCount ? `${formatCount(lotsCount)} lots parked` : '',
              ]
                .filter(Boolean)
                .join(' · ')

  const activeFilterCount = [
    marketplace,
    query,
    sellerQuery,
    recentOnly,
    filterDates,
    verdict !== 'all',
    mediaType !== 'all',
    purchase !== 'all',
    saleType !== 'all',
    enablePrice,
  ].filter(Boolean).length

  const from = rows.length ? offset + 1 : 0
  const to = offset + rows.length

  return (
    <div className="page review-page">
      <header className="page-head review-page-head">
        <div>
          <h1>Review marketplace sales</h1>
          <p className="muted small">
            Pick a media type, open a Discogs-match pile, then select a row to edit under the table.
          </p>
        </div>
      </header>

      <div className={`review-workspace${filtersOpen ? ' filters-open' : ''}`}>
        {filtersOpen && (
          <aside className="review-filters" aria-label="Find listings">
            <div className="review-filters-head">
              <h2>Find listings</h2>
              <button
                type="button"
                className="btn ghost"
                onClick={() => setFiltersOpen(false)}
              >
                Hide
              </button>
            </div>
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
                Reload
              </button>
            </div>
          </form>
          </aside>
        )}

        <div className="review-main">
          <section className="review-classify" aria-label="Media and identity breakdown">
            <div className="pill-row media-pill-row" role="tablist" aria-label="Media group">
              {MEDIA_GROUPS.map((group) => {
                const count = mediaCounts[group.id]
                return (
                  <button
                    key={group.id}
                    type="button"
                    className={group.id === mediaGroup ? 'pill active' : 'pill'}
                    onClick={() => applyMediaGroup(group.id)}
                  >
                    {group.label}
                    {count != null && <span className="pill-count">{formatCount(count)}</span>}
                  </button>
                )
              })}
            </div>
            {mediaGroup === 'Lots' && (
              <>
                <div className="pill-row" role="tablist" aria-label="Lot format">
                  {LOT_FORMATS.map((kind) => {
                    const count = lotFormatCounts[kind.id]
                    return (
                      <button
                        key={kind.id}
                        type="button"
                        className={kind.id === lotFormat ? 'pill active' : 'pill'}
                        onClick={() => applyLotFormat(kind.id)}
                      >
                        {kind.label}
                        {count != null && <span className="pill-count">{formatCount(count)}</span>}
                      </button>
                    )
                  })}
                </div>
                {Object.keys(lotQuality).length > 0 && (
                  <p className="muted small lot-quality-note">
                    Lot media mix:{' '}
                    {Object.entries(lotQuality)
                      .filter(([, n]) => Number(n) > 0)
                      .map(([label, n]) => `${label} ${Number(n).toLocaleString()}`)
                      .join(' · ')}
                    . Blank/print rows are still bulk lots — Media now labels them as lots instead of
                    empty cells.
                  </p>
                )}
              </>
            )}
            {mediaGroup === 'Lots' ? (
              <div className="identity-pill-row" role="tablist" aria-label="Lot progress">
                {LOT_PROGRESS_PILES.map((pile) => {
                  const count = lotProgressCounts[pile.id]
                  const showing = pile.id === lotProgress
                  return (
                    <button
                      key={pile.id}
                      type="button"
                      className={showing ? 'identity-chip active' : 'identity-chip'}
                      onClick={() => applyLotProgress(pile.id)}
                      aria-pressed={showing}
                    >
                      <span className="identity-chip-label">{pile.label}</span>
                      {count != null && (
                        <span className="identity-chip-count">{formatCount(count)}</span>
                      )}
                    </button>
                  )
                })}
              </div>
            ) : (
              <div className="identity-pill-row" role="tablist" aria-label="Identity pile">
                {IDENTITY_PILES.map((pile) => {
                  const count =
                    pile.id === 'all'
                      ? identityCounts.all ?? musicTotal ?? total ?? undefined
                      : identityCounts[pile.id]
                  const showing = pile.id === identityPile
                  return (
                    <button
                      key={pile.id}
                      type="button"
                      className={showing ? 'identity-chip active' : 'identity-chip'}
                      onClick={() => applyIdentityPile(pile.id)}
                      aria-pressed={showing}
                    >
                      <span className="identity-chip-label">{pile.label}</span>
                      {count != null && (
                        <span className="identity-chip-count">{formatCount(count)}</span>
                      )}
                    </button>
                  )
                })}
              </div>
            )}
            <p className="muted small review-mix">{mixCaption}</p>
          </section>

          <div className="review-table-chrome">
            <Tabs tabs={[...TABS]} active={tab} onChange={changeTab} />
            <div className="toolbar review-toolbar">
              <form className="review-quick-search" onSubmit={submit}>
                <input
                  type="search"
                  placeholder="Search title, ID, seller, artist…"
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  aria-label="Search listings"
                />
                <button className="btn" type="submit">
                  Search
                </button>
              </form>
              <button
                type="button"
                className={filtersOpen ? 'btn primary' : 'btn'}
                onClick={() => setFiltersOpen((open) => !open)}
              >
                Filters{activeFilterCount ? ` · ${activeFilterCount}` : ''}
              </button>
              <button
                type="button"
                className="btn"
                disabled={exporting || loading}
                onClick={() => void exportCsv()}
              >
                {exporting ? 'Exporting…' : 'Export CSV'}
              </button>
              <div className="spacer" />
              <span className="muted small">
                {loading
                  ? 'Loading…'
                  : rows.length
                    ? `${from}–${to}${total != null ? ` of ${total.toLocaleString()}` : ''}`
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
          </div>

          {error && <p className="error">{error}</p>}
          {exportNote && <p className="muted small">{exportNote}</p>}
          {toast && (
            <div
              className={`review-toast${toast.leaving ? ' is-leaving' : ''}`}
              role="status"
              aria-live="polite"
            >
              {toast.text}
            </div>
          )}

          {tab === 'data_status' && (
            <p className="muted small">
              Work queue: listings that still lack a collector verdict or notes. Same filters as
              Recent apply.
            </p>
          )}
          {tab === 'insights' && (
            <>
              <section className="refresh-chart-grid" style={{ marginBottom: '0.75rem' }}>
                <BarChart title="By marketplace (this page)" data={insightBars.marketplaces} horizontal />
                <BarChart title="By media (this page)" data={insightBars.media} horizontal />
                <BarChart title="By identity status (this page)" data={insightBars.status} horizontal />
              </section>
              <ScrapingModalityLegend caption="Live comps sources for this page — Yahoo Auctions / フリマ / eBay / Gripsweat (Buyee legacy)." />
              {selected ? (
                <InsightsCurator
                  marketplace={selected.marketplace}
                  listingId={selected.listingId}
                />
              ) : (
                <div className="status-banner tone-info" style={{ margin: '0.75rem 0' }}>
                  Select a listing below to open the Insights curator (Pressing / Components /
                  Condition / Auction behavior / Scores).
                </div>
              )}
            </>
          )}

          <div className="review-stack">
            <div className="review-grid">
              {!error ? (
                <DataGrid
                  rows={rows}
                  columns={reviewColumnDefs(rows)}
                  height={selected ? 320 : 'calc(100vh - 280px)'}
                  onRowClick={openRow}
                  getRowId={listingKeyFromRow}
                  selectedRowId={selectedRowId}
                />
              ) : null}
            </div>
            {selected && (
              <ReviewEditor
                marketplace={selected.marketplace}
                listingId={selected.listingId}
                onSaved={handleSaved}
                onClose={() => setSelected(null)}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
