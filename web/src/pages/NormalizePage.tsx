import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const queueColumns: ColDef[] = [
  { field: 'work_status', headerName: 'Status', width: 120 },
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'listing_id', headerName: 'Listing', width: 130 },
  { field: 'artist', headerName: 'Artist', width: 150 },
  { field: 'title', headerName: 'Title', width: 240, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'catalog_number', headerName: 'Catalog #', width: 120 },
  { field: 'media_type', headerName: 'Media', width: 90 },
  { field: 'blocker_code', headerName: 'Blocker', width: 140 },
  { field: 'priority', headerName: 'Priority', width: 100 },
]

const batchColumns: ColDef[] = [
  { field: 'id', headerName: 'Batch', width: 280 },
  { field: 'status', headerName: 'Status', width: 120 },
  { field: 'created_at', headerName: 'Created', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'created_by', headerName: 'By', width: 140 },
  { field: 'row_count', headerName: 'Rows', width: 90 },
]

export default function NormalizePage() {
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [batches, setBatches] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson(`/api/library/normalize/queue${qs({ q: query, limit: 400 })}`)
      .then((payload) => {
        if (cancelled) return
        const obj = payload as Row
        setRows(extractRows(payload).rows)
        setBatches(Array.isArray(obj.batches) ? (obj.batches as Row[]) : [])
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

  return (
    <div className="page">
      <header className="page-head">
        <h1>Normalize & clean data</h1>
        <p className="muted">
          Prioritized cleanup queue and recent normalization batches. Write-back still uses the
          Streamlit workbench for audited mutations.
        </p>
      </header>

      <form className="toolbar" onSubmit={onSearch}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search queue…"
          aria-label="Search normalize queue"
        />
        <button className="btn primary" type="submit">
          Search
        </button>
        <span className="muted small">{loading ? 'Loading…' : `${rows.length} queue rows`}</span>
      </form>

      {error && <p className="error">{error}</p>}
      <DataGrid rows={rows} columns={queueColumns} height={360} />

      <h2>Recent batches</h2>
      <DataGrid rows={batches} columns={batchColumns} height={240} />
    </div>
  )
}
