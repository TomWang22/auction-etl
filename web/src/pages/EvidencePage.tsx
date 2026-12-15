import { useEffect, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows } from '../lib/rows'

const columns: ColDef[] = [
  { field: 'display_name', headerName: 'Source', width: 240 },
  { field: 'source_key', headerName: 'Key', width: 180 },
  { field: 'source_type', headerName: 'Type', width: 140 },
  { field: 'label', headerName: 'Label', width: 320 },
]

export default function EvidencePage() {
  const [rows, setRows] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson('/api/library/evidence/sources')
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
        <h1>Add pressing evidence</h1>
        <p className="muted">
          Active evidence sources used when supporting pressing identity or completeness claims.
          Packet upload and review still live in the Streamlit tools for now.
        </p>
      </header>

      <p className="muted small">{loading ? 'Loading…' : `${rows.length} active sources`}</p>
      {error && <p className="error">{error}</p>}
      <DataGrid rows={rows} columns={columns} height={480} />
    </div>
  )
}
