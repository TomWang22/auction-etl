import { useEffect, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const sourceColumns: ColDef[] = [
  { field: 'display_name', headerName: 'Source', width: 220 },
  { field: 'source_key', headerName: 'Key', width: 160 },
  { field: 'source_type', headerName: 'Type', width: 120 },
]

const componentColumns: ColDef[] = [
  { field: 'code', headerName: 'Code', width: 140 },
  { field: 'display_name', headerName: 'Name', width: 200 },
  { field: 'description', headerName: 'Description', width: 280, tooltipValueGetter: (p) => formatCell(p.value) },
  {
    field: 'applicable_media',
    headerName: 'Media',
    width: 200,
    valueFormatter: (p) => (Array.isArray(p.value) ? p.value.join(', ') : formatCell(p.value)),
  },
  { field: 'sort_order', headerName: 'Order', width: 90 },
]

export default function EvidenceBulkPage() {
  const [sources, setSources] = useState<Row[]>([])
  const [components, setComponents] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    Promise.all([
      fetchJson('/api/library/evidence/sources'),
      fetchJson('/api/library/components'),
    ])
      .then(([sourcePayload, componentPayload]) => {
        if (cancelled) return
        setSources(extractRows(sourcePayload).rows)
        setComponents(extractRows(componentPayload).rows)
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
        <h1>Review evidence in bulk</h1>
        <p className="muted">
          Active evidence sources and collector components. Packet staging and bulk observation
          write-back still use the Streamlit admin tools.
        </p>
      </header>

      {error && <p className="error">{error}</p>}
      <p className="muted small">{loading ? 'Loading…' : `${sources.length} sources · ${components.length} components`}</p>

      <h2>Evidence sources</h2>
      <DataGrid rows={sources} columns={sourceColumns} height={240} />

      <h2>Component types</h2>
      <DataGrid rows={components} columns={componentColumns} height={360} />
    </div>
  )
}