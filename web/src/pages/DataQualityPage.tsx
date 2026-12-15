import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef } from 'ag-grid-community'
import BarChart from '../components/BarChart'
import type { BarDatum } from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const columns: ColDef[] = [
  { field: 'readiness_status', headerName: 'Status', width: 110 },
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'listing_id', headerName: 'Listing', width: 130 },
  { field: 'artist', headerName: 'Artist', width: 150 },
  { field: 'title', headerName: 'Title', flex: 1, minWidth: 220, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'catalog_number', headerName: 'Catalog #', width: 120 },
  { field: 'media_type', headerName: 'Media', width: 90 },
  { field: 'pressing_id', headerName: 'Pressing', width: 90 },
  { field: 'reference_status', headerName: 'Reference', width: 140 },
  {
    field: 'selected_price_usd',
    headerName: 'USD',
    width: 90,
    valueFormatter: (p) => {
      if (p.value == null || p.value === '') return ''
      const n = Number(p.value)
      return Number.isNaN(n) ? formatCell(p.value) : `$${n.toFixed(2)}`
    },
  },
  {
    field: 'blockers',
    headerName: 'Blockers',
    flex: 1.2,
    minWidth: 280,
    tooltipValueGetter: (p) =>
      Array.isArray(p.value) ? p.value.join('\n') : formatCell(p.value),
    valueFormatter: (p) =>
      Array.isArray(p.value) ? p.value.join('; ') : formatCell(p.value),
  },
]

export default function DataQualityPage() {
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [stats, setStats] = useState<Row>({})
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson(`/api/library/readiness${qs({ q: query, limit: 400 })}`)
      .then((payload) => {
        if (cancelled) return
        setRows(extractRows(payload).rows)
        setStats(((payload as Row).stats as Row) || {})
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [query])

  function onSearch(e: FormEvent) {
    e.preventDefault()
    setQuery(q.trim())
  }

  const chips = useMemo(
    () => [
      { label: 'Total', value: stats.total },
      { label: 'Ready', value: stats.ready },
      { label: 'Blocked', value: stats.blocked },
      { label: 'Pressing assigned', value: stats.pressing_assigned },
      { label: 'Reference configured', value: stats.reference_configured },
    ],
    [stats],
  )

  const blockerBars: BarDatum[] = useMemo(() => {
    const raw = stats.top_blockers
    if (!Array.isArray(raw)) return []
    return raw.slice(0, 8).map((item) => {
      const row = item as { reason?: string; count?: number }
      const reason = String(row.reason || 'Unknown')
      return {
        label: reason.length > 42 ? `${reason.slice(0, 40)}…` : reason,
        value: Number(row.count || 0),
      }
    })
  }, [stats])

  const referenceConfigured = Number(stats.reference_configured || 0)
  const blocked = Number(stats.blocked || 0)

  return (
    <div className="page">
      <header className="page-head">
        <h1>Data quality & readiness</h1>
        <p className="muted">
          Normalization gates for exact-pressing comparables. A listing stays blocked until every
          gate passes — especially a configured pressing completeness reference.
        </p>
      </header>

      <div className="stat-row">
        {chips.map((item) => (
          <div key={item.label} className="stat-chip">
            <span className="muted small">{item.label}</span>
            <strong>{formatCell(item.value)}</strong>
          </div>
        ))}
      </div>

      {blocked > 0 && referenceConfigured === 0 && (
        <div className="status-banner tone-warn">
          Almost every row is blocked because pressing completeness references are not configured
          yet (`warehouse.pressing_component_expectation` is nearly empty). Assigning a pressing is
          not enough — configure expected components for that pressing in Reference Record Admin /
          Guided workflow before rows can become Ready.
        </div>
      )}

      <div className="refresh-chart-grid">
        <BarChart title="Top blocker reasons" data={blockerBars} horizontal height={240} />
        <div className="chart-card">
          <h3>What “Blocked” means</h3>
          <p className="muted small">
            Six gates: exact pressing assigned, completeness reference configured, condition market
            factor, completeness market factor, selected USD price, and enough exact-pressing
            comparables. Any missing gate keeps the row blocked.
          </p>
          <p className="muted small">
            `NOT_CONFIGURED` on Reference means that pressing has no expected components yet — the
            dominant reason in this warehouse.
          </p>
        </div>
      </div>

      <form className="toolbar" onSubmit={onSearch}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search artist, title, catalog #…"
          aria-label="Search readiness"
        />
        <button className="btn primary" type="submit">
          Search
        </button>
        <span className="muted small">{loading ? 'Loading…' : `${rows.length} rows`}</span>
      </form>

      {error && <p className="error">{error}</p>}
      <DataGrid rows={rows} columns={columns} height={480} />
    </div>
  )
}
