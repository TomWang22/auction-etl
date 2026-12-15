import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const columns: ColDef[] = [
  { field: 'display_artist', headerName: 'Artist', width: 160 },
  { field: 'display_title', headerName: 'Title', width: 220 },
  { field: 'catalog_number', headerName: 'Catalog #', width: 130 },
  { field: 'media_type', headerName: 'Media', width: 90 },
  { field: 'label_name', headerName: 'Label', width: 140 },
  { field: 'country', headerName: 'Country', width: 100 },
  { field: 'release_year', headerName: 'Year', width: 80 },
  { field: 'assigned_listing_count', headerName: 'Listings', width: 100 },
  { field: 'reference_row_count', headerName: 'Reference rows', width: 130 },
  { field: 'pressing_id', headerName: 'Pressing', width: 100 },
  {
    field: 'pressing_variant_label',
    headerName: 'Variant',
    width: 160,
    valueFormatter: (p) => formatCell(p.value),
  },
]

export default function GuidedWorkflowPage() {
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [total, setTotal] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson(`/api/library/cohorts${qs({ q: query, limit: 400 })}`)
      .then((payload) => {
        if (cancelled) return
        const extracted = extractRows(payload)
        setRows(extracted.rows)
        setTotal(Number((payload as Row).total ?? extracted.rows.length))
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
        <h1>Guided pressing workflow</h1>
        <p className="muted">
          Exact-pressing cohorts for identity, evidence, completeness, condition, and readiness work.
        </p>
      </header>

      <form className="toolbar" onSubmit={onSearch}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search artist, title, catalog #…"
          aria-label="Search cohorts"
        />
        <button className="btn primary" type="submit">
          Search
        </button>
        <span className="muted small">{loading ? 'Loading…' : `${total} cohorts`}</span>
      </form>

      {error && <p className="error">{error}</p>}
      <DataGrid rows={rows} columns={columns} height={560} />
    </div>
  )
}
