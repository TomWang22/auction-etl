import { useEffect, useMemo, useState } from 'react'
import type { ChangeEvent, FormEvent } from 'react'
import type { ColDef, ICellRendererParams } from 'ag-grid-community'
import BarChart from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import DistributionChart from '../components/DistributionChart'
import ScatterChart from '../components/ScatterChart'
import Tabs from '../components/Tabs'
import ThumbCell from '../components/ThumbCell'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const ANALYSIS_TABS = [
  { id: 'history', label: 'Price history' },
  { id: 'distribution', label: 'Price distribution' },
  { id: 'activity', label: 'Sale activity' },
  { id: 'summary', label: 'Marketplace and sellers' },
  { id: 'sales', label: 'Comparable sales' },
] as const

type AnalysisTab = (typeof ANALYSIS_TABS)[number]['id']

const marketplaceColumns: ColDef[] = [
  { field: 'marketplace', headerName: 'Marketplace', flex: 1, minWidth: 140 },
  { field: 'sales', headerName: 'Sales', width: 90 },
  { field: 'minimum', headerName: 'Minimum (USD)', width: 130, valueFormatter: (p) => money(p.value) },
  { field: 'median', headerName: 'Median (USD)', width: 120, valueFormatter: (p) => money(p.value) },
  { field: 'average', headerName: 'Average (USD)', width: 130, valueFormatter: (p) => money(p.value) },
  { field: 'maximum', headerName: 'Maximum (USD)', width: 130, valueFormatter: (p) => money(p.value) },
]

const sellerColumns: ColDef[] = [
  { field: 'marketplace', headerName: 'Marketplace', width: 130 },
  { field: 'seller', headerName: 'Seller', flex: 1, minWidth: 160 },
  { field: 'sales', headerName: 'Sales', width: 90 },
  { field: 'median', headerName: 'Median (USD)', width: 120, valueFormatter: (p) => money(p.value) },
  { field: 'average', headerName: 'Average (USD)', width: 130, valueFormatter: (p) => money(p.value) },
  { field: 'latest', headerName: 'Latest (USD)', width: 120, valueFormatter: (p) => money(p.value) },
]

function money(v: unknown): string {
  if (v === null || v === undefined || v === '') return ''
  const n = typeof v === 'number' ? v : Number(v)
  if (Number.isNaN(n)) return formatCell(v)
  return `$${n.toFixed(2)}`
}

function catalogLabel(row: Row): string {
  const parts = [
    row.release_year != null ? String(row.release_year) : '',
    row.album_title ? String(row.album_title) : '',
    row.catalog_number ? String(row.catalog_number) : '',
    row.media_type ? String(row.media_type) : '',
    row.sale_count != null ? `${row.sale_count} sale(s)` : '',
    row.marketplaces ? String(row.marketplaces) : '',
  ]
  return parts.filter(Boolean).join('  ·  ')
}

function monthKey(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`
}

const salesColumns: ColDef[] = [
  { field: 'cover_url', headerName: 'Cover', width: 72, cellRenderer: ThumbCell, sortable: false, filter: false },
  { field: 'ended_at', headerName: 'Sold', width: 150, valueFormatter: (p) => formatCell(p.value) },
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'sale_type', headerName: 'Sale type', width: 110 },
  {
    field: 'gross_price_usd',
    headerName: 'USD',
    width: 100,
    valueFormatter: (p) => money(p.value),
  },
  { field: 'currency', headerName: 'Cur', width: 70 },
  { field: 'gross_price', headerName: 'Price', width: 100, valueFormatter: (p) => formatCell(p.value) },
  { field: 'bid_count', headerName: 'Bids', width: 80 },
  { field: 'seller', headerName: 'Seller', width: 160 },
  { field: 'title', headerName: 'Title', width: 360, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'media_condition', headerName: 'Media', width: 100 },
  { field: 'cover_condition', headerName: 'Cover cond.', width: 110 },
  {
    field: 'auction_url',
    headerName: 'Link',
    width: 90,
    cellRenderer: (p: ICellRendererParams<Row>) => {
      const href = p.value
      if (!href || typeof href !== 'string') return null
      return (
        <a href={href} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
          Open
        </a>
      )
    },
  },
]

export default function SalesByPressingPage() {
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [catalog, setCatalog] = useState<Row[]>([])
  const [artists, setArtists] = useState<string[]>([])
  const [artist, setArtist] = useState('')
  const [trackedOnly, setTrackedOnly] = useState(true)
  const [trackedArtists, setTrackedArtists] = useState<string[]>([])
  const [selected, setSelected] = useState<Row | null>(null)
  const [sales, setSales] = useState<Row[]>([])
  const [stats, setStats] = useState<Row>({})
  const [error, setError] = useState<string | null>(null)
  const [loadingCatalog, setLoadingCatalog] = useState(false)
  const [loadingSales, setLoadingSales] = useState(false)
  const [analysisTab, setAnalysisTab] = useState<AnalysisTab>('history')
  const [marketFilter, setMarketFilter] = useState<string[]>([])
  const [sellerFilter, setSellerFilter] = useState<string[]>([])

  useEffect(() => {
    let cancelled = false
    setLoadingCatalog(true)
    setError(null)
    fetchJson(
      `/api/analytics/pressings${qs({
        q: query,
        artist,
        limit: 500,
        tracked_only: trackedOnly ? 1 : 0,
      })}`,
    )
      .then((payload) => {
        if (cancelled) return
        const obj = payload as Row
        const rows = extractRows(payload).rows
        const artistList = Array.isArray(obj.artists)
          ? (obj.artists as string[])
          : Array.isArray(obj.tracked_artists)
            ? (obj.tracked_artists as string[])
            : []
        setCatalog(rows)
        setArtists(artistList.map(String))
        setTrackedArtists(
          Array.isArray(obj.tracked_artists) ? (obj.tracked_artists as string[]) : [],
        )
        if (!artist && artistList.length === 1) {
          setArtist(String(artistList[0]))
          return
        }
        setSelected((current) => {
          if (!artist || !rows.length) return null
          if (!current) return rows[0]
          const still = rows.find(
            (row) =>
              row.catalog_number === current.catalog_number &&
              row.media_type === current.media_type,
          )
          return still || rows[0]
        })
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoadingCatalog(false))
    return () => {
      cancelled = true
    }
  }, [query, trackedOnly, artist])

  useEffect(() => {
    if (!selected?.catalog_number) {
      setSales([])
      setStats({})
      setMarketFilter([])
      setSellerFilter([])
      return
    }
    let cancelled = false
    setLoadingSales(true)
    setError(null)
    setMarketFilter([])
    setSellerFilter([])
    const catalogNumber = String(selected.catalog_number)
    const mediaType = selected.media_type != null ? String(selected.media_type) : ''
    fetchJson(
      `/api/analytics/pressings/sales${qs({
        catalog_number: catalogNumber,
        media_type: mediaType,
        limit: 500,
      })}`,
    )
      .then((payload) => {
        if (cancelled) return
        const obj = payload && typeof payload === 'object' ? (payload as Row) : {}
        setStats((obj.stats as Row) || {})
        setSales(extractRows(payload).rows)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoadingSales(false))
    return () => {
      cancelled = true
    }
  }, [selected])

  // With Tracked artists only, show just the canonical tracked labels (no alias soup).
  const artistOptions = useMemo(() => {
    const source =
      trackedOnly && trackedArtists.length > 0 ? trackedArtists : [...trackedArtists, ...artists]
    const names: string[] = []
    const seen = new Set<string>()
    for (const name of source) {
      const label = name.trim()
      if (!label) continue
      const key = label.toLowerCase()
      if (seen.has(key)) continue
      seen.add(key)
      names.push(label)
    }
    return names.sort((a, b) => a.localeCompare(b))
  }, [artists, trackedArtists, trackedOnly])

  const catalogOptions = useMemo(
    () =>
      catalog.map((row, index) => ({
        key: `${row.catalog_number}::${row.media_type}::${index}`,
        row,
        label: catalogLabel(row),
      })),
    [catalog],
  )

  const marketplaceChoices = useMemo(() => {
    const set = new Set<string>()
    for (const row of sales) {
      const value = String(row.marketplace || '').trim()
      if (value) set.add(value)
    }
    return [...set].sort((a, b) => a.localeCompare(b))
  }, [sales])

  const sellerChoices = useMemo(() => {
    const set = new Set<string>()
    for (const row of sales) {
      const value = String(row.seller || '').trim()
      if (value) set.add(value)
    }
    return [...set].sort((a, b) => a.localeCompare(b))
  }, [sales])

  const filteredSales = useMemo(() => {
    return sales.filter((row) => {
      const marketplace = String(row.marketplace || '').trim()
      const seller = String(row.seller || '').trim()
      if (marketFilter.length && !marketFilter.includes(marketplace)) return false
      if (sellerFilter.length && !sellerFilter.includes(seller)) return false
      return true
    })
  }, [sales, marketFilter, sellerFilter])

  const scatterPoints = useMemo(
    () =>
      filteredSales
        .map((row) => {
          const ended = row.ended_at != null ? Date.parse(String(row.ended_at)) : NaN
          const price = Number(row.gross_price_usd)
          if (!Number.isFinite(ended) || !Number.isFinite(price)) return null
          return {
            x: ended,
            y: price,
            group: String(row.marketplace || 'sale'),
            label: `${row.marketplace} · ${money(price)} · ${row.title || row.listing_id || ''}`,
          }
        })
        .filter((p): p is NonNullable<typeof p> => p != null),
    [filteredSales],
  )

  const monthlyBars = useMemo(() => {
    const counts = new Map<string, number>()
    for (const row of filteredSales) {
      if (row.ended_at == null) continue
      const key = monthKey(String(row.ended_at))
      if (!key) continue
      counts.set(key, (counts.get(key) || 0) + 1)
    }
    return [...counts.entries()]
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([label, value]) => ({ label, value }))
  }, [filteredSales])

  const distributionSeries = useMemo(() => {
    const byMarketplace = new Map<string, number[]>()
    for (const row of filteredSales) {
      const price = Number(row.gross_price_usd)
      if (!Number.isFinite(price)) continue
      const key = String(row.marketplace || 'unknown')
      const list = byMarketplace.get(key) || []
      list.push(price)
      byMarketplace.set(key, list)
    }
    return [...byMarketplace.entries()].map(([label, values]) => ({ label, values }))
  }, [filteredSales])

  const marketplaceSummary = useMemo(() => {
    const groups = new Map<string, number[]>()
    for (const row of filteredSales) {
      const price = Number(row.gross_price_usd)
      if (!Number.isFinite(price)) continue
      const key = String(row.marketplace || 'unknown')
      const list = groups.get(key) || []
      list.push(price)
      groups.set(key, list)
    }
    return [...groups.entries()]
      .map(([marketplace, values]) => {
        const sorted = [...values].sort((a, b) => a - b)
        return {
          marketplace,
          sales: sorted.length,
          minimum: sorted[0],
          median: sorted[Math.floor((sorted.length - 1) / 2)],
          average: sorted.reduce((sum, value) => sum + value, 0) / sorted.length,
          maximum: sorted[sorted.length - 1],
        }
      })
      .sort((a, b) => b.sales - a.sales)
  }, [filteredSales])

  const sellerSummary = useMemo(() => {
    type Acc = { prices: number[]; latest: number; ended: number }
    const groups = new Map<string, Acc>()
    for (const row of filteredSales) {
      const price = Number(row.gross_price_usd)
      if (!Number.isFinite(price)) continue
      const marketplace = String(row.marketplace || 'unknown')
      const seller = String(row.seller || '—')
      const key = `${marketplace}::${seller}`
      const ended = row.ended_at != null ? Date.parse(String(row.ended_at)) : 0
      const current = groups.get(key) || { prices: [], latest: price, ended: 0 }
      current.prices.push(price)
      if (ended >= current.ended) {
        current.ended = ended
        current.latest = price
      }
      groups.set(key, current)
    }
    return [...groups.entries()]
      .map(([key, value]) => {
        const [marketplace, seller] = key.split('::')
        const sorted = [...value.prices].sort((a, b) => a - b)
        return {
          marketplace,
          seller,
          sales: sorted.length,
          median: sorted[Math.floor((sorted.length - 1) / 2)],
          average: sorted.reduce((sum, price) => sum + price, 0) / sorted.length,
          latest: value.latest,
        }
      })
      .sort((a, b) => b.sales - a.sales || b.median - a.median)
  }, [filteredSales])

  const filteredStats = useMemo(() => {
    const prices = filteredSales
      .map((row) => Number(row.gross_price_usd))
      .filter((value) => Number.isFinite(value))
    if (!prices.length) {
      return { sales: 0, min_usd: null, max_usd: null, avg_usd: null }
    }
    return {
      sales: prices.length,
      min_usd: Math.min(...prices),
      max_usd: Math.max(...prices),
      avg_usd: prices.reduce((sum, value) => sum + value, 0) / prices.length,
    }
  }, [filteredSales])

  const heroStats = useMemo(() => {
    const marketplaces = new Set(
      filteredSales.map((row) => String(row.marketplace || '')).filter(Boolean),
    )
    const sellers = new Set(filteredSales.map((row) => String(row.seller || '')).filter(Boolean))
    const usingFilter = marketFilter.length > 0 || sellerFilter.length > 0
    return {
      stored_sales: usingFilter
        ? filteredStats.sales
        : Number(selected?.sale_count ?? stats.sales ?? sales.length),
      marketplaces: usingFilter
        ? marketplaces.size
        : Number(selected?.marketplace_count ?? marketplaces.size),
      sellers: usingFilter ? sellers.size : Number(selected?.seller_count ?? sellers.size),
      min_usd: usingFilter ? filteredStats.min_usd : stats.min_usd,
      max_usd: usingFilter ? filteredStats.max_usd : stats.max_usd,
      avg_usd: usingFilter ? filteredStats.avg_usd : stats.avg_usd,
    }
  }, [filteredSales, filteredStats, marketFilter, sellerFilter, sales.length, selected, stats])

  function toggleMarket(name: string) {
    setMarketFilter((current) =>
      current.includes(name) ? current.filter((item) => item !== name) : [...current, name],
    )
  }

  function onSellerSelect(e: ChangeEvent<HTMLSelectElement>) {
    const values = [...e.target.selectedOptions].map((option) => option.value)
    setSellerFilter(values)
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    setQuery(q.trim())
  }

  function onPick(key: string) {
    const found = catalogOptions.find((o) => o.key === key)
    if (found) setSelected(found.row)
  }

  const selectedKey =
    selected == null
      ? ''
      : catalogOptions.find(
          (o) =>
            o.row.catalog_number === selected.catalog_number &&
            o.row.media_type === selected.media_type,
        )?.key || ''

  return (
    <div className="page">
      <header className="page-head">
        <h1>Sales by pressing</h1>
        <p className="muted">
          Pick an artist first, then the pressing recorded under their name. Prices use stored USD
          across Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat.
        </p>
      </header>

      <form className="toolbar" onSubmit={submit}>
        <label className="field inline-field">
          <span>Artist</span>
          <select
            value={artist}
            onChange={(e) => {
              setArtist(e.target.value)
              setSelected(null)
              setQuery('')
              setQ('')
            }}
            aria-label="Artist"
            style={{ minWidth: 240 }}
          >
            <option value="">Select an artist…</option>
            {artistOptions.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <input
          type="search"
          placeholder="Then search catalog or album under this artist"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          style={{ width: 300 }}
          disabled={!artist}
        />
        <button className="btn primary" type="submit" disabled={!artist}>
          Search
        </button>
        <label className="check-inline">
          <input
            type="checkbox"
            checked={trackedOnly}
            onChange={(e) => setTrackedOnly(e.target.checked)}
          />
          Tracked artists only
        </label>
        <div className="spacer" />
        <span className="muted small">
          {loadingCatalog
            ? 'Loading…'
            : artist
              ? `${catalog.length} pressing(s) for ${artist}`
              : 'Pick an artist first'}
        </span>
      </form>

      {!artist && (
        <p className="muted small">
          Choose one artist first so the pressing list never mixes names
          {trackedArtists.length
            ? ` (${trackedArtists.slice(0, 6).join(', ')}${trackedArtists.length > 6 ? '…' : ''})`
            : ''}
          .
        </p>
      )}
      {artist && (
        <p className="muted small">
          Pressings recorded under <strong>{artist}</strong> only
          {query ? ` · matching “${query}”` : ''}.
        </p>
      )}

      {error && <p className="error">{error}</p>}

      <label className="field">
        <span>Pressing under this artist</span>
        <select
          value={selectedKey}
          onChange={(e) => onPick(e.target.value)}
          disabled={!artist || !catalogOptions.length}
          className="record-select"
        >
          {!artist && <option value="">Select an artist first</option>}
          {artist && !catalogOptions.length && <option value="">No pressings for this artist</option>}
          {catalogOptions.map((o) => (
            <option key={o.key} value={o.key}>
              {o.label}
            </option>
          ))}
        </select>
      </label>

      {selected && (
        <div className="pressing-hero">
          {typeof selected.cover_url === 'string' && selected.cover_url ? (
            <img
              src={selected.cover_url}
              alt=""
              width={120}
              height={120}
              className="pressing-cover"
              referrerPolicy="no-referrer"
            />
          ) : null}
          <div className="stack" style={{ gap: 6 }}>
            <strong>
              {[selected.artist_name, selected.album_title, selected.catalog_number]
                .filter(Boolean)
                .join(' · ')}
            </strong>
            <span className="muted">
              {[selected.media_type, selected.marketplaces].filter(Boolean).join(' · ')}
            </span>
            <div className="stat-row">
              <div className="stat-chip">
                <span className="muted small">Stored sales</span>
                <strong>{formatCell(heroStats.stored_sales)}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">Marketplaces</span>
                <strong>{formatCell(heroStats.marketplaces)}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">Sellers</span>
                <strong>{formatCell(heroStats.sellers)}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">min usd</span>
                <strong>{money(heroStats.min_usd)}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">max usd</span>
                <strong>{money(heroStats.max_usd)}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">avg usd</span>
                <strong>{money(heroStats.avg_usd)}</strong>
              </div>
            </div>
          </div>
        </div>
      )}

      {selected && (
        <>
          <div className="toolbar comparable-filters">
            <span className="muted small">Comparables</span>
            <div className="pill-row" role="group" aria-label="Marketplace filter">
              {marketplaceChoices.map((name) => {
                const active = marketFilter.length === 0 || marketFilter.includes(name)
                return (
                  <button
                    key={name}
                    type="button"
                    className={
                      marketFilter.includes(name)
                        ? 'pill active'
                        : marketFilter.length === 0
                          ? 'pill'
                          : 'pill'
                    }
                    aria-pressed={marketFilter.includes(name)}
                    onClick={() => toggleMarket(name)}
                    style={{ opacity: active ? 1 : 0.45 }}
                  >
                    {name}
                  </button>
                )
              })}
              {marketFilter.length > 0 && (
                <button type="button" className="btn" onClick={() => setMarketFilter([])}>
                  All marketplaces
                </button>
              )}
            </div>
            <label className="field inline-field">
              <span>Sellers</span>
              <select
                multiple
                value={sellerFilter}
                onChange={onSellerSelect}
                aria-label="Seller filter"
                size={Math.min(6, Math.max(3, sellerChoices.length || 3))}
                style={{ minWidth: 220 }}
              >
                {sellerChoices.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            {sellerFilter.length > 0 && (
              <button type="button" className="btn" onClick={() => setSellerFilter([])}>
                All sellers
              </button>
            )}
            <span className="muted small">
              {loadingSales
                ? 'Loading…'
                : `${filteredSales.length.toLocaleString()} of ${sales.length.toLocaleString()} sales`}
            </span>
          </div>

          <Tabs
            tabs={[...ANALYSIS_TABS]}
            active={analysisTab}
            onChange={(id) => setAnalysisTab(id)}
          />
          <div className="chart-tab-panel">
            {analysisTab === 'history' && (
              <>
                <ScatterChart
                  title="Price history (sale date × USD)"
                  points={scatterPoints}
                  height={360}
                />
                <h3>Sales history</h3>
                <p className="muted small">
                  Each row is one completed sale. Non-USD prices keep the original amount and show
                  the stored USD conversion beside it.
                </p>
                <DataGrid rows={filteredSales} columns={salesColumns} height={320} />
              </>
            )}

            {analysisTab === 'distribution' && (
              <DistributionChart
                title="Price distribution"
                subtitle="Min/max whiskers with quartiles and median."
                series={distributionSeries}
              />
            )}

            {analysisTab === 'activity' && (
              <BarChart
                title="Completed-sale volume"
                data={monthlyBars}
                height={360}
              />
            )}

            {analysisTab === 'summary' && (
              <>
                <h3>Marketplace summary</h3>
                <DataGrid rows={marketplaceSummary} columns={marketplaceColumns} height={240} />
                <h3>Seller summary</h3>
                <DataGrid rows={sellerSummary} columns={sellerColumns} height={280} />
              </>
            )}

            {analysisTab === 'sales' && (
              <>
                <div className="toolbar">
                  <strong>
                    {loadingSales
                      ? 'Loading sales…'
                      : `${filteredSales.length} comparable sale(s)`}
                  </strong>
                </div>
                <DataGrid rows={filteredSales} columns={salesColumns} height={420} />
              </>
            )}
          </div>
          <p className="muted small">
            One record keeps Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat together (Buyee
            twins collapse to Yahoo when ids match). Charts use stored USD; each row still shows the
            original amount. Zero-bid auctions are left out. Marketplace pills and seller
            multi-select narrow the comparable set like Streamlit.
          </p>
        </>
      )}
    </div>
  )
}
