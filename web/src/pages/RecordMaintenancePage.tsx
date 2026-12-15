import { useEffect, useMemo, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { formatCell } from '../lib/rows'

const batchColumns: ColDef[] = [
  { field: 'id', headerName: 'Batch', width: 280 },
  { field: 'status', headerName: 'Status', width: 120 },
  { field: 'created_at', headerName: 'Created', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'created_by', headerName: 'By', width: 140 },
  { field: 'recorded_row_outcomes', headerName: 'Outcomes', width: 110 },
  { field: 'source_key', headerName: 'Source', width: 140 },
]

const eventColumns: ColDef[] = [
  { field: 'created_at', headerName: 'When', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'entity_type', headerName: 'Entity', width: 140 },
  { field: 'action', headerName: 'Action', width: 140 },
  { field: 'actor', headerName: 'Actor', width: 140 },
  { field: 'reason', headerName: 'Reason', width: 260, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'batch_id', headerName: 'Batch', width: 220 },
]

export default function RecordMaintenancePage() {
  const [batches, setBatches] = useState<Row[]>([])
  const [events, setEvents] = useState<Row[]>([])
  const [stats, setStats] = useState<Row>({})
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson<Row>('/api/library/record-maintenance?limit=100')
      .then((payload) => {
        if (cancelled) return
        setBatches(Array.isArray(payload.batches) ? (payload.batches as Row[]) : [])
        setEvents(Array.isArray(payload.events) ? (payload.events as Row[]) : [])
        setStats((payload.stats as Row) || {})
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [])

  const chips = useMemo(
    () => [
      { label: 'Bulk batches', value: stats.bulk_batches },
      { label: 'Audit events', value: stats.audit_events },
    ],
    [stats],
  )

  return (
    <div className="page">
      <header className="page-head">
        <h1>Advanced record maintenance</h1>
        <p className="muted">
          Audited bulk-import batches and recent reference audit events. Restores and mutations stay
          in the Streamlit admin tools.
        </p>
      </header>

      <div className="stat-row">
        {chips.map((item) => (
          <div key={item.label} className="stat-chip">
            <span className="muted small">{item.label}</span>
            <strong>{formatCell(item.value)}</strong>
          </div>
        ))}
        {loading && <span className="muted small">Loading…</span>}
      </div>

      {error && <p className="error">{error}</p>}

      <h2>Bulk batches</h2>
      <DataGrid rows={batches} columns={batchColumns} height={280} />

      <h2>Audit events</h2>
      <DataGrid rows={events} columns={eventColumns} height={320} />
    </div>
  )
}