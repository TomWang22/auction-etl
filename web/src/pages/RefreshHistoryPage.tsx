import { useEffect, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'
import { Link } from 'react-router-dom'

const columns: ColDef[] = [
  { field: 'id', headerName: 'Job', width: 280 },
  { field: 'status', headerName: 'Status', width: 120 },
  { field: 'trigger', headerName: 'Trigger', width: 120 },
  { field: 'requested_by', headerName: 'Requested by', width: 160 },
  { field: 'created_at', headerName: 'Created', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'started_at', headerName: 'Started', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'finished_at', headerName: 'Finished', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'error_message', headerName: 'Error', width: 260, tooltipValueGetter: (p) => formatCell(p.value) },
]

export default function RefreshHistoryPage() {
  const [rows, setRows] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson('/api/refresh/jobs?limit=100')
      .then((payload) => {
        if (!cancelled) setRows(extractRows(payload).rows)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [])

  return (
    <div className="page">
      <header className="page-head">
        <h1>Refresh history & exports</h1>
        <p className="muted">
          Previous marketplace refresh jobs. Start a new run from{' '}
          <Link to="/refresh">Refresh marketplace sales</Link>.
        </p>
      </header>

      <p className="muted small">{loading ? 'Loading…' : `${rows.length} jobs`}</p>
      {error && <p className="error">{error}</p>}
      <DataGrid rows={rows} columns={columns} height={560} />
    </div>
  )
}