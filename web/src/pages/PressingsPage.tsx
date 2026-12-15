import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const columns: ColDef[] = [
  { field: 'artist', headerName: 'Artist', width: 180 },
  { field: 'canonical_title', headerName: 'Title', width: 240 },
  { field: 'catalog_number', headerName: 'Catalog #', width: 140 },
  { field: 'label', headerName: 'Label', width: 140 },
  { field: 'release_year', headerName: 'Year', width: 80 },
  { field: 'release_country', headerName: 'Country', width: 100 },
  { field: 'release_format', headerName: 'Format', width: 100 },
  { field: 'release_type', headerName: 'Type', width: 110 },
  {
    field: 'matrices',
    headerName: 'Matrices',
    width: 220,
    valueFormatter: (p) =>
      Array.isArray(p.value) ? p.value.join(' / ') : formatCell(p.value),
  },
  { field: 'pressing_reference_id', headerName: 'ID', width: 90 },
]

export default function PressingsPage() {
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
    fetchJson(`/api/library/pressings${qs({ q: query, limit: 500 })}`)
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
        <h1>Manage pressings</h1>
        <p className="muted">
          Physical pressing identities, catalog numbers, labels, matrices, countries, and years.
        </p>
      </header>

      <form className="toolbar" onSubmit={onSearch}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search artist, title, catalog #, label…"
          aria-label="Search pressings"
        />
        <button className="btn primary" type="submit">
          Search
        </button>
        <span className="muted small">{loading ? 'Loading…' : `${total} pressings`}</span>
      </form>

      {error && <p className="error">{error}</p>}
      <DataGrid rows={rows} columns={columns} height={560} />
    </div>
  )
}
