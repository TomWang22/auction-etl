import { useEffect, useMemo, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import { Link } from 'react-router-dom'
import BarChart from '../components/BarChart'
import type { BarDatum } from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import StackedBarChart from '../components/StackedBarChart'
import { colorForSeries } from '../components/StackedBarChart'
import { downloadUrl, fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { useAuthUser } from '../lib/auth'
import { extractRows, formatCell } from '../lib/rows'

const REPORT_PRESETS = [
  'Historical sales',
  'Recent additions',
  'Collector review',
  'Pricing',
  'Compact',
] as const

const REPORT_MARKETPLACES = [
  { id: 'yahoo_auction', label: 'Yahoo Auctions' },
  { id: 'yahoo_fleamarket', label: 'Yahoo フリマ' },
  { id: 'ebay', label: 'eBay' },
  { id: 'gripsweat', label: 'Gripsweat' },
  { id: 'buyee', label: 'Buyee' },
  { id: 'discogs', label: 'Discogs' },
] as const

type ActivityPayload = {
  windows?: string[]
  window?: string
  this_week?: number
  previous_week?: number
  chart_columns?: string[]
  chart?: Array<Record<string, string | number>>
  by_marketplace?: Array<{ marketplace: string; count: number }>
  rows?: Row[]
  total?: number
  caption?: string
}

const jobColumns: ColDef[] = [
  { field: 'id', headerName: 'Job', width: 260, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'state', headerName: 'State', width: 110 },
  { field: 'status', headerName: 'Status', width: 110 },
  { field: 'trigger', headerName: 'Trigger', width: 110 },
  { field: 'requested_by', headerName: 'Requested by', width: 150 },
  {
    field: 'created_at',
    headerName: 'Created',
    width: 160,
    valueFormatter: (p) => formatCell(p.value),
  },
  {
    field: 'started_at',
    headerName: 'Started',
    width: 160,
    valueFormatter: (p) => formatCell(p.value),
  },
  {
    field: 'finished_at',
    headerName: 'Finished',
    width: 160,
    valueFormatter: (p) => formatCell(p.value),
  },
  {
    field: 'error_message',
    headerName: 'Error',
    flex: 1,
    minWidth: 180,
    tooltipValueGetter: (p) => formatCell(p.value),
  },
]

const additionColumns: ColDef[] = [
  { field: 'marketplace', headerName: 'Marketplace', width: 140 },
  { field: 'listing_id', headerName: 'Listing', width: 140 },
  { field: 'title', headerName: 'Title', flex: 1, minWidth: 220 },
  { field: 'catalog_number', headerName: 'Catalog', width: 120 },
  { field: 'added', headerName: 'Added', width: 140 },
]

export default function RefreshHistoryPage() {
  const user = useAuthUser()
  const isAdmin = Boolean(user?.is_system_admin)
  const [rows, setRows] = useState<Row[]>([])
  const [activity, setActivity] = useState<ActivityPayload | null>(null)
  const [windowName, setWindowName] = useState('Last 14 days')
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [exportNote, setExportNote] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const [reportPreset, setReportPreset] =
    useState<(typeof REPORT_PRESETS)[number]>('Historical sales')
  const [reportMarketplaces, setReportMarketplaces] = useState<string[]>(
    REPORT_MARKETPLACES.map((row) => row.id),
  )
  const [reportRecentDays, setReportRecentDays] = useState('')
  const [reportSearch, setReportSearch] = useState('')
  const [reportLimit, setReportLimit] = useState(5000)
  const [reportBusy, setReportBusy] = useState(false)
  const [reportNote, setReportNote] = useState<string | null>(null)

  async function exportAdditions() {
    setExporting(true)
    setExportNote(null)
    try {
      await downloadUrl(
        `/api/refresh/activity.csv?window=${encodeURIComponent(windowName)}`,
        `refresh-additions-${windowName.replace(/\s+/g, '-').toLowerCase()}.csv`,
        'text/csv',
      )
      setExportNote(`Downloaded additions for ${windowName}`)
    } catch (e) {
      setExportNote(e instanceof Error ? e.message : 'Export failed')
    } finally {
      setExporting(false)
    }
  }

  async function exportWarehouseReport() {
    setReportBusy(true)
    setReportNote(null)
    try {
      const days = Number(reportRecentDays)
      await downloadUrl(
        `/api/refresh/report.csv${qs({
          preset: reportPreset,
          marketplaces: reportMarketplaces.join(','),
          recent_days: Number.isFinite(days) && days > 0 ? days : undefined,
          search: reportSearch.trim() || undefined,
          limit: reportLimit,
        })}`,
        `auction-report-${reportPreset.replace(/\s+/g, '-').toLowerCase()}.csv`,
        'text/csv',
      )
      setReportNote(`Downloaded ${reportPreset} report`)
    } catch (e) {
      setReportNote(e instanceof Error ? e.message : 'Report export failed')
    } finally {
      setReportBusy(false)
    }
  }

  function toggleMarketplace(id: string) {
    setReportMarketplaces((current) =>
      current.includes(id)
        ? current.filter((value) => value !== id)
        : [...current, id],
    )
  }

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    Promise.all([
      fetchJson('/api/refresh/jobs?limit=100'),
      fetchJson<ActivityPayload>(
        `/api/refresh/activity?window=${encodeURIComponent(windowName)}`,
      ),
    ])
      .then(([jobsPayload, activityPayload]) => {
        if (cancelled) return
        setRows(extractRows(jobsPayload).rows)
        setActivity(activityPayload)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [windowName])

  const daySeries = useMemo(() => {
    const columns = activity?.chart_columns || []
    return columns.map((label, index) => ({
      key: label,
      label,
      color: colorForSeries(index, label),
    }))
  }, [activity])

  const dayPoints = useMemo(() => {
    const chart = activity?.chart || []
    const columns = activity?.chart_columns || []
    return chart.map((point) => {
      const values: Record<string, number> = {}
      for (const col of columns) values[col] = Number(point[col] || 0)
      return { label: String(point.Day || '').slice(5), values }
    })
  }, [activity])

  const platformBars: BarDatum[] = useMemo(
    () =>
      (activity?.by_marketplace || []).map((row) => ({
        label: row.marketplace,
        value: Number(row.count || 0),
      })),
    [activity],
  )

  return (
    <div className="page">
      <header className="page-head">
        <h1>Refresh history & exports</h1>
        <p className="muted">
          Intake charts by marketplace plus prior refresh jobs. Start a new run from{' '}
          <Link to="/refresh">Refresh marketplace sales</Link>.
        </p>
      </header>

      {error && <p className="error">{error}</p>}

      <section className="refresh-status">
        <div className="refresh-status-head">
          <h2>Intake breakdown</h2>
          <p className="muted small">
            {loading ? 'Loading…' : 'Catalog additions captured across marketplaces.'}
          </p>
        </div>
        <div className="stat-row">
          <div className="stat-chip">
            <span className="muted small">This week</span>
            <strong>{Number(activity?.this_week || 0).toLocaleString()}</strong>
          </div>
          <div className="stat-chip">
            <span className="muted small">Previous week</span>
            <strong>{Number(activity?.previous_week || 0).toLocaleString()}</strong>
          </div>
          <div className="stat-chip">
            <span className="muted small">In {windowName.toLowerCase()}</span>
            <strong>{Number(activity?.total || 0).toLocaleString()}</strong>
          </div>
        </div>
        <div className="pill-row" role="tablist" aria-label="Ingestion window">
          {(activity?.windows || ['This run', 'Today', 'This week', 'Last 14 days']).map((name) => (
            <button
              key={name}
              type="button"
              className={name === windowName ? 'pill active' : 'pill'}
              onClick={() => setWindowName(name)}
            >
              {name}
            </button>
          ))}
        </div>
        <div className="refresh-chart-grid">
          <StackedBarChart
            title="Additions by day"
            subtitle="Stacked by marketplace"
            series={daySeries}
            points={dayPoints}
            height={220}
          />
          <BarChart
            title={`Platforms · ${windowName}`}
            data={platformBars}
            horizontal
            height={220}
          />
        </div>
        <div className="toolbar">
          <button
            type="button"
            className="btn"
            disabled={exporting || loading || !(activity?.rows || []).length}
            onClick={() => void exportAdditions()}
          >
            {exporting ? 'Exporting…' : 'Export additions CSV'}
          </button>
          {exportNote && <span className="muted small">{exportNote}</span>}
        </div>
        <p className="muted small">
          {activity?.caption || 'Pick a window to inspect recent catalog rows.'}
        </p>
        <DataGrid rows={activity?.rows || []} columns={additionColumns} height={280} />
      </section>

      {isAdmin && (
        <section className="refresh-status">
          <div className="refresh-status-head">
            <h2>Formatted warehouse report</h2>
            <p className="muted small">
              System-admin export of collector-review rows (same presets as Streamlit Browse &amp;
              export).
            </p>
          </div>
          <div className="toolbar" style={{ flexWrap: 'wrap', gap: '0.55rem' }}>
            <label className="field">
              <span>Preset</span>
              <select
                value={reportPreset}
                onChange={(e) =>
                  setReportPreset(e.target.value as (typeof REPORT_PRESETS)[number])
                }
              >
                {REPORT_PRESETS.map((name) => (
                  <option key={name} value={name}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Recent days</span>
              <input
                type="number"
                min={1}
                max={3650}
                placeholder="All history"
                value={reportRecentDays}
                onChange={(e) => setReportRecentDays(e.target.value)}
                style={{ width: 110 }}
              />
            </label>
            <label className="field">
              <span>Search</span>
              <input
                value={reportSearch}
                onChange={(e) => setReportSearch(e.target.value)}
                placeholder="Title / seller / id…"
              />
            </label>
            <label className="field">
              <span>Row limit</span>
              <input
                type="number"
                min={1}
                max={100000}
                value={reportLimit}
                onChange={(e) => setReportLimit(Number(e.target.value) || 5000)}
                style={{ width: 110 }}
              />
            </label>
            <button
              type="button"
              className="btn primary"
              disabled={reportBusy || reportMarketplaces.length === 0}
              onClick={() => void exportWarehouseReport()}
            >
              {reportBusy ? 'Exporting…' : 'Download report CSV'}
            </button>
            {reportNote && <span className="muted small">{reportNote}</span>}
          </div>
          <div className="pill-row" style={{ marginTop: '0.45rem' }}>
            {REPORT_MARKETPLACES.map((row) => {
              const on = reportMarketplaces.includes(row.id)
              return (
                <button
                  key={row.id}
                  type="button"
                  className={on ? 'pill active' : 'pill'}
                  onClick={() => toggleMarketplace(row.id)}
                >
                  {row.label}
                </button>
              )
            })}
          </div>
        </section>
      )}

      <section className="refresh-status">
        <div className="refresh-status-head">
          <h2>Previous refresh jobs</h2>
          <p className="muted small">{rows.length} jobs · download JSON for a run log dump</p>
        </div>
        <DataGrid
          rows={rows}
          columns={[
            ...jobColumns,
            {
              field: 'id',
              headerName: '',
              width: 120,
              colId: 'download',
              cellRenderer: (p: { value?: unknown }) => {
                const id = String(p.value || '')
                if (!id) return null
                return (
                  <button
                    type="button"
                    className="btn"
                    onClick={() =>
                      void downloadUrl(
                        `/api/refresh/jobs/${encodeURIComponent(id)}.json`,
                        `refresh-job-${id}.json`,
                        'application/json',
                      ).catch((e: Error) => setExportNote(e.message))
                    }
                  >
                    Log
                  </button>
                )
              },
            },
          ]}
          height={420}
        />
      </section>
    </div>
  )
}
