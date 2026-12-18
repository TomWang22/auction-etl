import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef, ICellRendererParams } from 'ag-grid-community'
import BarChart from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import DistributionChart from '../components/DistributionChart'
import PriceHistoryChart from '../components/PriceHistoryChart'
import type { PriceHistoryPoint } from '../components/PriceHistoryChart'
import Tabs from '../components/Tabs'
import ThumbCell from '../components/ThumbCell'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { mediaTypeLabel } from '../lib/reviewNav'
import { extractRows, formatCell } from '../lib/rows'

import {
  readDisplayCurrency,
  writeDisplayCurrency,
  type DisplayCurrency,
} from '../lib/displayCurrency'

const ANALYSIS_TABS = [
  { id: 'history', label: 'Price history' },
  { id: 'distribution', label: 'Price distribution' },
  { id: 'activity', label: 'Sale activity' },
  { id: 'summary', label: 'Marketplace and sellers' },
  { id: 'sales', label: 'Comparable sales' },
] as const

type AnalysisTab = (typeof ANALYSIS_TABS)[number]['id']

function moneyColumns(currency: DisplayCurrency): { marketplace: ColDef[]; seller: ColDef[] } {
  const fmt = (value: unknown) => money(value, currency)
  const unit = currency
  return {
    marketplace: [
      { field: 'marketplace', headerName: 'Marketplace', flex: 1, minWidth: 140 },
      { field: 'sales', headerName: 'Sales', width: 90 },
      { field: 'minimum', headerName: `Minimum (${unit})`, width: 130, valueFormatter: (p) => fmt(p.value) },
      { field: 'median', headerName: `Median (${unit})`, width: 120, valueFormatter: (p) => fmt(p.value) },
      { field: 'average', headerName: `Average (${unit})`, width: 130, valueFormatter: (p) => fmt(p.value) },
      { field: 'maximum', headerName: `Maximum (${unit})`, width: 130, valueFormatter: (p) => fmt(p.value) },
    ],
    seller: [
      { field: 'marketplace', headerName: 'Marketplace', width: 130 },
      { field: 'seller', headerName: 'Seller', flex: 1, minWidth: 160 },
      { field: 'sales', headerName: 'Sales', width: 90 },
      { field: 'median', headerName: `Median (${unit})`, width: 120, valueFormatter: (p) => fmt(p.value) },
      { field: 'average', headerName: `Average (${unit})`, width: 130, valueFormatter: (p) => fmt(p.value) },
      { field: 'latest', headerName: `Latest (${unit})`, width: 120, valueFormatter: (p) => fmt(p.value) },
    ],
  }
}

function money(v: unknown, currency: DisplayCurrency = 'USD'): string {
  if (v === null || v === undefined || v === '') return '—'
  const n = typeof v === 'number' ? v : Number(v)
  if (Number.isNaN(n)) return formatCell(v)
  if (currency === 'JPY') return `¥${Math.round(n).toLocaleString()}`
  return `$${n.toFixed(2)}`
}

function nativeMoney(amount: unknown, currencyCode: unknown): string {
  const code = String(currencyCode || '').trim().toUpperCase() || '—'
  const n = typeof amount === 'number' ? amount : Number(amount)
  if (!Number.isFinite(n)) return '—'
  if (code === 'JPY') return `¥${Math.round(n).toLocaleString()}`
  if (code === 'USD') return `$${n.toFixed(2)}`
  return `${n.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${code}`
}

function sessionJpyPerUsd(rows: Row[]): number | null {
  const rates: number[] = []
  for (const row of rows) {
    const code = String(row.currency || '').trim().toUpperCase()
    const rate = Number(row.fx_rate_to_usd)
    if (code === 'JPY' && Number.isFinite(rate) && rate > 0) rates.push(1 / rate)
  }
  if (!rates.length) return null
  rates.sort((a, b) => a - b)
  return rates[Math.floor((rates.length - 1) / 2)]
}

/** Convert a sale into the page display currency using stored FX when needed. */
function displayPrice(
  row: Row,
  currency: DisplayCurrency,
  fallbackJpyPerUsd: number | null,
): number | null {
  // Purchased = owned: prefer the collector paid amount on Bought rows so the
  // historical chart reflects where this account bought the copy.
  const purchase = Number(row.purchase_price)
  const purchaseCode = String(row.purchase_currency || '').trim().toUpperCase()
  const isBought =
    String(row.ownership || '').trim() === 'Bought' ||
    (Number.isFinite(purchase) && purchase > 0)
  if (isBought && Number.isFinite(purchase) && purchase > 0) {
    const rate = Number(row.fx_rate_to_usd)
    if (currency === 'USD') {
      if (!purchaseCode || purchaseCode === 'USD') return purchase
      if (purchaseCode === 'JPY' && Number.isFinite(rate) && rate > 0) {
        return purchase * rate
      }
      if (purchaseCode === 'JPY' && fallbackJpyPerUsd != null && fallbackJpyPerUsd > 0) {
        return purchase / fallbackJpyPerUsd
      }
      if (Number.isFinite(rate) && rate > 0 && purchaseCode !== 'USD') {
        return purchase * rate
      }
    } else {
      if (purchaseCode === 'JPY') return purchase
      if ((!purchaseCode || purchaseCode === 'USD') && fallbackJpyPerUsd != null) {
        return purchase * fallbackJpyPerUsd
      }
      if (Number.isFinite(rate) && rate > 0 && purchaseCode === 'USD') {
        return purchase / rate
      }
    }
  }

  const native = Number(row.gross_price)
  const usd = Number(row.gross_price_usd)
  const code = String(row.currency || '').trim().toUpperCase()
  const rate = Number(row.fx_rate_to_usd)

  if (currency === 'USD') {
    if (code === 'USD' && Number.isFinite(native)) return native
    if (Number.isFinite(usd)) return usd
    if (Number.isFinite(native) && Number.isFinite(rate) && rate > 0) return native * rate
    return null
  }

  // JPY display
  if (code === 'JPY' && Number.isFinite(native)) return native
  if (Number.isFinite(usd) && Number.isFinite(rate) && rate > 0 && code !== 'USD') {
    // Recover native when row was priced in JPY-equivalent via fx.
    return usd / rate
  }
  if (Number.isFinite(usd) && Number.isFinite(rate) && rate > 0) return usd / rate
  if (Number.isFinite(usd) && fallbackJpyPerUsd != null) return usd * fallbackJpyPerUsd
  return null
}

function formatDateTime(value: unknown): string {
  if (value == null || value === '') return '—'
  const d = new Date(String(value))
  if (Number.isNaN(d.getTime())) return String(value)
  return d.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function auctionRunLabel(opening: unknown, ended: unknown, saleType: string): string | undefined {
  if (saleType !== 'Auction' || opening == null || opening === '') return undefined
  const start = formatDateTime(opening)
  const end = formatDateTime(ended)
  if (start === '—' || end === '—') return undefined
  return `${start} → ${end}`
}

function catalogLabel(row: Row): string {
  const media = row.media_type ? mediaTypeLabel(String(row.media_type)) : ''
  const parts = [
    row.release_year != null ? String(row.release_year) : '',
    row.album_title ? String(row.album_title) : '',
    row.catalog_number ? String(row.catalog_number) : '',
    media && media !== 'its format' ? media : '',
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
  {
    field: 'ownership',
    headerName: 'Ownership',
    width: 110,
    valueGetter: (p) =>
      String(p.data?.ownership || '').trim() === 'Bought' ||
      (Number(p.data?.purchase_price) > 0)
        ? 'Bought'
        : 'Market',
  },
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'sale_type', headerName: 'Sale type', width: 110 },
  {
    field: 'purchase_price',
    headerName: 'You paid',
    width: 110,
    valueGetter: (p) => {
      const amount = p.data?.purchase_price
      if (amount == null || amount === '') return ''
      return nativeMoney(amount, p.data?.purchase_currency || 'USD')
    },
  },
  {
    field: 'gross_price_usd',
    headerName: 'USD',
    width: 100,
    valueFormatter: (p) => money(p.value, 'USD'),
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

type OwnedCopyChip = {
  catalog: string
  title: string
  artist: string
  thumb: string
  copies: number
}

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
  const [displayCurrency, setDisplayCurrency] = useState<DisplayCurrency>(() =>
    readDisplayCurrency('USD'),
  )
  const [ownedCopies, setOwnedCopies] = useState<OwnedCopyChip[]>([])

  useEffect(() => {
    let cancelled = false
    fetchJson('/api/collection/acquisition')
      .then((payload) => {
        if (cancelled) return
        const rows = extractRows(payload).rows.filter(
          (row) => String(row.queue || '') === 'purchased',
        )
        const byCat = new Map<string, OwnedCopyChip>()
        for (const row of rows) {
          const catalog = String(row.catalog_number || row.manual_catalog_number || '')
            .trim()
          if (!catalog) continue
          const key = catalog.replace(/[^A-Za-z0-9]/g, '').toUpperCase()
          if (!key) continue
          const current = byCat.get(key)
          if (current) {
            current.copies += 1
            continue
          }
          byCat.set(key, {
            catalog,
            title: String(row.title || row.album_title || catalog).trim(),
            artist: String(row.artist || row.artist_name || '').trim(),
            thumb: String(
              row.discogs_thumb_url || row.listing_image_url || row.image_url || '',
            ).trim(),
            copies: 1,
          })
        }
        setOwnedCopies(
          [...byCat.values()].sort((a, b) =>
            (a.artist || a.title).localeCompare(b.artist || b.title),
          ),
        )
      })
      .catch(() => {
        if (!cancelled) setOwnedCopies([])
      })
    return () => {
      cancelled = true
    }
  }, [])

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
            (row) => row.catalog_number === current.catalog_number,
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
    fetchJson(
      `/api/analytics/pressings/sales${qs({
        catalog_number: catalogNumber,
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
      catalog.map((row) => ({
        key: String(row.catalog_number || ''),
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

  const jpyPerUsd = useMemo(() => sessionJpyPerUsd(filteredSales), [filteredSales])

  const pricedSales = useMemo(() => {
    return filteredSales
      .map((row) => {
        const price = displayPrice(row, displayCurrency, jpyPerUsd)
        if (price == null) return null
        return { row, price }
      })
      .filter((item): item is { row: Row; price: number } => item != null)
  }, [filteredSales, displayCurrency, jpyPerUsd])

  const undatedCount = useMemo(
    () =>
      pricedSales.filter((item) => {
        const ended = item.row.ended_at != null ? Date.parse(String(item.row.ended_at)) : NaN
        return !Number.isFinite(ended)
      }).length,
    [pricedSales],
  )

  const historyPoints = useMemo((): PriceHistoryPoint[] => {
    const points: PriceHistoryPoint[] = []
    for (const { row, price } of pricedSales) {
      const ended = row.ended_at != null ? Date.parse(String(row.ended_at)) : NaN
      if (!Number.isFinite(ended)) continue
      const saleType = String(row.sale_type || 'Sale')
      const bidRaw = Number(row.bid_count)
      const title = String(row.title || '').trim()
      const bought =
        String(row.ownership || '').trim() === 'Bought' ||
        Number(row.purchase_price) > 0
      const nativeLabel = bought
        ? nativeMoney(row.purchase_price, row.purchase_currency || row.currency)
        : nativeMoney(row.gross_price, row.currency)
      points.push({
        x: ended,
        y: price,
        marketplace: String(row.marketplace || 'sale'),
        saleType,
        bidCount: saleType === 'Auction' && Number.isFinite(bidRaw) ? bidRaw : null,
        seller: String(row.seller || '').trim(),
        completedLabel: formatDateTime(row.ended_at),
        displayPriceLabel: money(price, displayCurrency),
        nativePriceLabel: nativeLabel,
        mediaCondition: String(row.media_condition || '').trim() || 'Unknown',
        coverCondition: String(row.cover_condition || '').trim() || 'Unknown',
        auctionRunLabel: auctionRunLabel(row.opening_at, row.ended_at, saleType),
        title: title || undefined,
        ownership: bought ? 'Bought' : 'Market',
      })
    }
    return points.sort((a, b) => a.x - b.x)
  }, [pricedSales, displayCurrency])

  const chartMetrics = useMemo(() => {
    const prices = historyPoints.map((p) => p.y).sort((a, b) => a - b)
    if (!prices.length) {
      return {
        sales: 0,
        median: null as number | null,
        mean: null as number | null,
        min: null as number | null,
        max: null as number | null,
        latest: null as number | null,
      }
    }
    const latestPoint = [...historyPoints].sort((a, b) => b.x - a.x)[0]
    return {
      sales: prices.length,
      median: prices[Math.floor((prices.length - 1) / 2)],
      mean: prices.reduce((sum, value) => sum + value, 0) / prices.length,
      min: prices[0],
      max: prices[prices.length - 1],
      latest: latestPoint?.y ?? null,
    }
  }, [historyPoints])

  const currencyFallbackNote =
    displayCurrency === 'JPY' && jpyPerUsd == null
      ? 'Some JPY conversions used stored USD only when an FX rate was missing.'
      : null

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
    const hasBought = pricedSales.some(
      ({ row }) =>
        String(row.ownership || '').trim() === 'Bought' || Number(row.purchase_price) > 0,
    )
    if (hasBought) {
      const byOwnership = new Map<string, number[]>()
      for (const { row, price } of pricedSales) {
        const key =
          String(row.ownership || '').trim() === 'Bought' || Number(row.purchase_price) > 0
            ? 'Bought'
            : 'Market'
        const list = byOwnership.get(key) || []
        list.push(price)
        byOwnership.set(key, list)
      }
      return ['Market', 'Bought']
        .filter((label) => byOwnership.has(label))
        .map((label) => ({ label, values: byOwnership.get(label) || [] }))
    }
    const byMarketplace = new Map<string, number[]>()
    for (const { row, price } of pricedSales) {
      const key = String(row.marketplace || 'unknown')
      const list = byMarketplace.get(key) || []
      list.push(price)
      byMarketplace.set(key, list)
    }
    return [...byMarketplace.entries()].map(([label, values]) => ({ label, values }))
  }, [pricedSales])

  const marketplaceSummary = useMemo(() => {
    const groups = new Map<string, number[]>()
    for (const { row, price } of pricedSales) {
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
  }, [pricedSales])

  const sellerSummary = useMemo(() => {
    type Acc = { prices: number[]; latest: number; ended: number }
    const groups = new Map<string, Acc>()
    for (const { row, price } of pricedSales) {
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
  }, [pricedSales])

  const heroStats = useMemo(() => {
    const marketplaces = new Set(
      filteredSales.map((row) => String(row.marketplace || '')).filter(Boolean),
    )
    const sellers = new Set(filteredSales.map((row) => String(row.seller || '')).filter(Boolean))
    const usingFilter = marketFilter.length > 0 || sellerFilter.length > 0
    return {
      stored_sales: usingFilter
        ? chartMetrics.sales
        : Number(selected?.sale_count ?? stats.sales ?? sales.length),
      marketplaces: usingFilter
        ? marketplaces.size
        : Number(selected?.marketplace_count ?? marketplaces.size),
      sellers: usingFilter ? sellers.size : Number(selected?.seller_count ?? sellers.size),
      min: usingFilter ? chartMetrics.min : chartMetrics.min,
      max: usingFilter ? chartMetrics.max : chartMetrics.max,
      avg: usingFilter ? chartMetrics.mean : chartMetrics.mean,
    }
  }, [
    filteredSales,
    chartMetrics,
    marketFilter,
    sellerFilter,
    sales.length,
    selected,
    stats,
  ])

  const moneyFmt = (value: unknown) => money(value, displayCurrency)
  const summaryColumns = useMemo(() => moneyColumns(displayCurrency), [displayCurrency])

  function toggleMarket(name: string) {
    setMarketFilter((current) =>
      current.includes(name) ? current.filter((item) => item !== name) : [...current, name],
    )
  }

  function toggleSeller(name: string) {
    setSellerFilter((current) =>
      current.includes(name) ? current.filter((item) => item !== name) : [...current, name],
    )
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    setQuery(q.trim())
  }

  function onPick(key: string) {
    const found = catalogOptions.find((o) => o.key === key)
    if (found) setSelected(found.row)
  }

  function pickOwnedCopy(copy: OwnedCopyChip) {
    setTrackedOnly(false)
    setMarketFilter([])
    setSellerFilter([])
    setAnalysisTab('history')
    if (copy.artist) setArtist(copy.artist)
    setQ(copy.catalog)
    setQuery(copy.catalog)
    setSelected({
      catalog_number: copy.catalog,
      artist_name: copy.artist || null,
      album_title: copy.title || null,
      cover_url: copy.thumb || null,
    })
  }

  const selectedKey =
    selected == null
      ? ''
      : catalogOptions.find((o) => o.row.catalog_number === selected.catalog_number)?.key ||
        ''

  return (
    <div className="page">
      <header className="page-head">
        <h1>Market prices</h1>
        <p className="muted">
          Start from a copy you own, or pick an artist then a catalog. Charts show market comps
          and mark Your purchase when that sale is one you bought. Display currency converts
          stored Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat amounts.
        </p>
      </header>

      {ownedCopies.length > 0 && (
        <section className="panel-card" style={{ marginBottom: '0.85rem' }}>
          <h3 style={{ marginTop: 0 }}>Your copies</h3>
          <p className="muted small" style={{ marginTop: 0 }}>
            Tap a record you own to open its market history — no need to know the catalog first.
          </p>
          <div className="owned-copy-chips">
            {ownedCopies.slice(0, 24).map((copy) => {
              const active =
                selected != null &&
                String(selected.catalog_number || '')
                  .replace(/[^A-Za-z0-9]/g, '')
                  .toUpperCase() ===
                  copy.catalog.replace(/[^A-Za-z0-9]/g, '').toUpperCase()
              return (
                <button
                  key={copy.catalog}
                  type="button"
                  className={active ? 'owned-copy-chip active' : 'owned-copy-chip'}
                  onClick={() => pickOwnedCopy(copy)}
                  title={`${copy.catalog}${copy.copies > 1 ? ` · ${copy.copies} owned` : ''}`}
                >
                  {copy.thumb ? (
                    <img src={copy.thumb} alt="" referrerPolicy="no-referrer" />
                  ) : (
                    <span className="owned-copy-chip-empty" aria-hidden />
                  )}
                  <span className="owned-copy-chip-body">
                    <strong>{copy.title}</strong>
                    <span className="muted small">
                      {[copy.artist, copy.catalog, copy.copies > 1 ? `${copy.copies}×` : '']
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  </span>
                </button>
              )
            })}
          </div>
          {ownedCopies.length > 24 ? (
            <p className="muted small">
              Showing 24 of {ownedCopies.length} owned catalogs — search below for the rest.
            </p>
          ) : null}
        </section>
      )}

      <h3>Or browse by artist</h3>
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
              {[
                selected.media_type
                  ? mediaTypeLabel(String(selected.media_type))
                  : '',
                selected.marketplaces,
              ]
                .filter(Boolean)
                .join(' · ')}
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
                <span className="muted small">Min</span>
                <strong>{moneyFmt(heroStats.min)}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">Max</span>
                <strong>{moneyFmt(heroStats.max)}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">Avg</span>
                <strong>{moneyFmt(heroStats.avg)}</strong>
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
            <div className="comparable-seller-filters">
              <span className="muted small">Sellers</span>
              <div className="pill-row" role="group" aria-label="Seller filter">
                {sellerChoices.map((name) => {
                  const active = sellerFilter.length === 0 || sellerFilter.includes(name)
                  return (
                    <button
                      key={name}
                      type="button"
                      className={sellerFilter.includes(name) ? 'pill active' : 'pill'}
                      aria-pressed={sellerFilter.includes(name)}
                      onClick={() => toggleSeller(name)}
                      style={{ opacity: active ? 1 : 0.45 }}
                      title={name}
                    >
                      {name}
                    </button>
                  )
                })}
                {sellerFilter.length > 0 && (
                  <button type="button" className="btn" onClick={() => setSellerFilter([])}>
                    All sellers
                  </button>
                )}
              </div>
            </div>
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
                <div className="toolbar comparable-filters">
                  <span className="muted small">Display currency</span>
                  <div className="pill-row" role="group" aria-label="Display currency">
                    {(['USD', 'JPY'] as DisplayCurrency[]).map((code) => (
                      <button
                        key={code}
                        type="button"
                        className={displayCurrency === code ? 'pill active' : 'pill'}
                        aria-pressed={displayCurrency === code}
                        onClick={() => {
                          setDisplayCurrency(code)
                          writeDisplayCurrency(code)
                        }}
                      >
                        {code}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="stat-row pressing-metrics">
                  <div className="stat-chip">
                    <span className="muted small">Comparable sales</span>
                    <strong>{chartMetrics.sales}</strong>
                  </div>
                  {Number(stats.bought) > 0 ||
                  historyPoints.some((p) => p.ownership === 'Bought') ? (
                    <div className="stat-chip">
                      <span className="muted small">Your purchases</span>
                      <strong>
                        {historyPoints.filter((p) => p.ownership === 'Bought').length ||
                          Number(stats.bought) ||
                          0}
                      </strong>
                    </div>
                  ) : null}
                  <div className="stat-chip">
                    <span className="muted small">Median</span>
                    <strong>{moneyFmt(chartMetrics.median)}</strong>
                  </div>
                  <div className="stat-chip">
                    <span className="muted small">Average</span>
                    <strong>{moneyFmt(chartMetrics.mean)}</strong>
                  </div>
                  <div className="stat-chip">
                    <span className="muted small">Minimum</span>
                    <strong>{moneyFmt(chartMetrics.min)}</strong>
                  </div>
                  <div className="stat-chip">
                    <span className="muted small">Maximum</span>
                    <strong>{moneyFmt(chartMetrics.max)}</strong>
                  </div>
                  <div className="stat-chip">
                    <span className="muted small">Latest</span>
                    <strong>{moneyFmt(chartMetrics.latest)}</strong>
                  </div>
                </div>
                {currencyFallbackNote && (
                  <p className="muted small">{currencyFallbackNote}</p>
                )}
                <PriceHistoryChart
                  title={`Price history (sale date × ${displayCurrency})`}
                  points={historyPoints}
                  formatY={(value) => money(value, displayCurrency)}
                  height={420}
                  undatedCount={undatedCount}
                />
                <h3>Sales history</h3>
                <p className="muted small">
                  Each row is one completed sale. Rows you own are tagged Bought — You paid uses
                  your purchase cost (purchased = owned). Hover a chart point for condition, sale
                  type, bids, seller, and auction run.
                </p>
                <DataGrid rows={filteredSales} columns={salesColumns} height={320} />
              </>
            )}

            {analysisTab === 'distribution' && (
              <DistributionChart
                title={`Price distribution (${displayCurrency})`}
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
                <DataGrid
                  rows={marketplaceSummary}
                  columns={summaryColumns.marketplace}
                  height={240}
                />
                <h3>Seller summary</h3>
                <DataGrid rows={sellerSummary} columns={summaryColumns.seller} height={280} />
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
            twins collapse to Yahoo when ids match). Charts use your display currency from stored
            prices and FX; Bought points use your purchase cost. Zero-bid auctions are left out.
            Marketplace and seller pills narrow the comparable set like Streamlit.
          </p>
        </>
      )}
    </div>
  )
}
