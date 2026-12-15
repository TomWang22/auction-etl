import { useEffect, useMemo, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import BarChart from '../components/BarChart'
import type { BarDatum } from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import DataView from '../components/DataView'
import Tabs from '../components/Tabs'
import { useApi } from '../components/useApi'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const TABS = [
  { id: 'shelf', label: 'Shelf' },
  { id: 'acquisition', label: 'Acquisition' },
  { id: 'spend', label: 'Spend' },
] as const
type TabId = (typeof TABS)[number]['id']

const shelfColumns: ColDef[] = [
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'listing_id', headerName: 'Listing', width: 140 },
  { field: 'artist_name', headerName: 'Artist', width: 160 },
  { field: 'title', headerName: 'Title', width: 280, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'seller', headerName: 'Seller', width: 120 },
  { field: 'catalog_number', headerName: 'Catalog #', width: 130 },
  { field: 'media_type', headerName: 'Media', width: 100 },
  { field: 'release_year', headerName: 'Year', width: 80 },
  { field: 'pressing_id', headerName: 'Pressing', width: 100 },
  { field: 'paid_amount', headerName: 'Paid', width: 100 },
  { field: 'paid_currency', headerName: 'Cur', width: 70 },
]

function pairsToBars(pairs: unknown): BarDatum[] {
  if (!Array.isArray(pairs)) return []
  return pairs
    .map((item) => {
      if (Array.isArray(item) && item.length >= 2) {
        return { label: String(item[0]), value: Number(item[1]) || 0 }
      }
      return null
    })
    .filter((item): item is BarDatum => item != null && item.value > 0)
}

export default function CollectionPage() {
  const [tab, setTab] = useState<TabId>('shelf')
  const [grain, setGrain] = useState<'week' | 'month' | 'year'>('year')
  const { data, error, loading } = useApi(`/api/collection/${tab}`)
  const [stats, setStats] = useState<Row | null>(null)
  const [statsError, setStatsError] = useState<string | null>(null)

  useEffect(() => {
    if (tab !== 'shelf' && tab !== 'acquisition') return
    let cancelled = false
    fetchJson<Row>(`/api/collection/stats${qs({ grain })}`)
      .then((payload) => {
        if (!cancelled) {
          setStats(payload)
          setStatsError(null)
        }
      })
      .catch((e: Error) => {
        if (!cancelled) {
          setStats(null)
          setStatsError(e.message)
        }
      })
    return () => {
      cancelled = true
    }
  }, [tab, grain])

  const shelfRows = useMemo(() => extractRows(data).rows, [data])
  const breakdown = (stats?.breakdown as Row) || {}
  const formatCounts = (stats?.format_counts as Row) || {}
  const yearSpan = (stats?.year_span as Row) || {}

  return (
    <div className="page">
      <header className="page-head">
        <h1>My collection</h1>
        <p className="muted">
          Shelf, Acquisition, and Spend — tallies stay scoped to your tracked artists.
        </p>
      </header>
      <Tabs tabs={[...TABS]} active={tab} onChange={setTab} />

      {(tab === 'shelf' || tab === 'acquisition') && (
        <section className="stats-panel">
          <div className="stat-row">
            <div className="stat-chip">
              <span className="muted small">Copies</span>
              <strong>{formatCell(stats?.total)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">LPs</span>
              <strong>{formatCell(formatCounts.lp)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">EPs</span>
              <strong>{formatCell(formatCounts.ep)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Other formats</span>
              <strong>{formatCell(formatCounts.other)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Year span</span>
              <strong>
                {yearSpan.min != null && yearSpan.max != null
                  ? `${yearSpan.min}–${yearSpan.max}`
                  : '—'}
              </strong>
            </div>
          </div>

          <div className="toolbar">
            <span className="muted small">When</span>
            {(['week', 'month', 'year'] as const).map((value) => (
              <button
                key={value}
                type="button"
                className={grain === value ? 'btn primary' : 'btn'}
                onClick={() => setGrain(value)}
              >
                {value[0].toUpperCase() + value.slice(1)}
              </button>
            ))}
            {statsError && <span className="error">{statsError}</span>}
          </div>

          <div className="chart-grid">
            <BarChart title="By artist" data={pairsToBars(breakdown.artists)} horizontal />
            <BarChart title="EPs, LPs, and packages" data={pairsToBars(breakdown.packages)} horizontal />
            <BarChart title="Decades" data={pairsToBars(breakdown.decades)} />
            <BarChart
              title={`Records by ${grain}`}
              data={pairsToBars(breakdown.periods)}
            />
            <BarChart title="Where they came from" data={pairsToBars(breakdown.shops)} />
            <BarChart title="Auction / fixed / OBO" data={pairsToBars(breakdown.types)} />
          </div>
        </section>
      )}

      {loading && <p className="muted">Loading…</p>}
      {error && <p className="error">{error}</p>}
      {tab === 'shelf' && !loading && !error && (
        <DataGrid rows={shelfRows} columns={shelfColumns} height={420} />
      )}
      {tab !== 'shelf' && data != null && !loading && <DataView payload={data} />}
    </div>
  )
}
