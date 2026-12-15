import { useEffect, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const columns: ColDef[] = [
  { field: 'priority', headerName: 'Priority', width: 100 },
  { field: 'rule_code', headerName: 'Rule', width: 160 },
  { field: 'active', headerName: 'Active', width: 90, valueFormatter: (p) => (p.value ? 'yes' : 'no') },
  { field: 'verdict_label', headerName: 'Verdict', width: 140 },
  { field: 'verdict_message', headerName: 'Message', width: 280, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'rule_name', headerName: 'Name', width: 180 },
  { field: 'description', headerName: 'Description', width: 260, tooltipValueGetter: (p) => formatCell(p.value) },
]

export default function ScoringRulesPage() {
  const [rows, setRows] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson('/api/library/scoring-rules')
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
        <h1>Scoring rules</h1>
        <p className="muted">
          Explicit deterministic rules used to calculate listing and market verdicts.
        </p>
      </header>
      <p className="muted small">{loading ? 'Loading…' : `${rows.length} rules`}</p>
      {error && <p className="error">{error}</p>}
      <DataGrid rows={rows} columns={columns} height={560} />
    </div>
  )
}
