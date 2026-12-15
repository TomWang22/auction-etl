import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef } from 'ag-grid-community'
import { useSearchParams } from 'react-router-dom'
import DataGrid from '../components/DataGrid'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const pressingColumns: ColDef[] = [
  { field: 'artist', headerName: 'Artist', width: 160 },
  { field: 'canonical_title', headerName: 'Title', width: 220 },
  { field: 'catalog_number', headerName: 'Catalog #', width: 130 },
  { field: 'release_format', headerName: 'Format', width: 100 },
  { field: 'pressing_reference_id', headerName: 'ID', width: 90 },
]

const contentColumns: ColDef[] = [
  { field: 'component_code', headerName: 'Component', width: 140 },
  { field: 'display_name', headerName: 'Name', width: 180 },
  { field: 'expectation_state', headerName: 'Expectation', width: 130 },
  { field: 'expected_quantity', headerName: 'Qty', width: 80 },
  { field: 'variant_label', headerName: 'Variant', width: 140 },
  { field: 'evidence_source', headerName: 'Evidence', width: 140 },
  { field: 'confidence', headerName: 'Confidence', width: 110 },
  {
    field: 'applies_to_pressing',
    headerName: 'Applies',
    width: 90,
    valueFormatter: (p) => (p.value ? 'yes' : 'no'),
  },
  { field: 'notes', headerName: 'Notes', width: 220, tooltipValueGetter: (p) => formatCell(p.value) },
]

export default function PressingContentsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const deepLinkId = Number(searchParams.get('pressing_id') || 0) || null
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [pressings, setPressings] = useState<Row[]>([])
  const [selected, setSelected] = useState<Row | null>(null)
  const [summary, setSummary] = useState<Row>({})
  const [rows, setRows] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [loadingContents, setLoadingContents] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson(`/api/library/pressings${qs({ q: query, limit: 200 })}`)
      .then((payload) => {
        if (!cancelled) setPressings(extractRows(payload).rows)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [query])

  // Deep-link: select matching search row, or synthesize a stub so contents still load.
  useEffect(() => {
    if (!deepLinkId) return
    const match = pressings.find(
      (row) => Number(row.pressing_reference_id) === deepLinkId,
    )
    if (match) {
      setSelected(match)
      return
    }
    if (loading) return
    setSelected((current) => {
      if (current && Number(current.pressing_reference_id) === deepLinkId) return current
      return { pressing_reference_id: deepLinkId, canonical_title: `#${deepLinkId}` }
    })
  }, [deepLinkId, pressings, loading])

  useEffect(() => {
    const id = selected?.pressing_reference_id
    if (id == null) {
      setRows([])
      setSummary({})
      return
    }
    let cancelled = false
    setLoadingContents(true)
    setError(null)
    fetchJson<Row>(`/api/library/pressing-contents/${encodeURIComponent(String(id))}`)
      .then((payload) => {
        if (cancelled) return
        setSummary((payload.summary as Row) || {})
        setRows(extractRows(payload).rows)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoadingContents(false))
    return () => {
      cancelled = true
    }
  }, [selected?.pressing_reference_id])

  function onSearch(e: FormEvent) {
    e.preventDefault()
    setQuery(q.trim())
  }

  function selectPressing(row: Row) {
    setSelected(row)
    const id = Number(row.pressing_reference_id || 0)
    if (id > 0) {
      setSearchParams({ pressing_id: String(id) })
    } else {
      setSearchParams({})
    }
  }

  const chips = useMemo(() => {
    const entries = Object.entries(summary).slice(0, 6)
    return entries.map(([label, value]) => ({
      label: label.replace(/_/g, ' '),
      value,
    }))
  }, [summary])

  return (
    <div className="page">
      <header className="page-head">
        <h1>Edit pressing contents</h1>
        <p className="muted">
          Components and quantities expected for an exact physical pressing.
        </p>
      </header>

      <form className="toolbar" onSubmit={onSearch}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Find a pressing…"
          aria-label="Search pressings"
        />
        <button className="btn primary" type="submit">
          Search
        </button>
        <span className="muted small">{loading ? 'Loading…' : `${pressings.length} pressings`}</span>
      </form>

      {error && <p className="error">{error}</p>}

      <DataGrid
        rows={pressings}
        columns={pressingColumns}
        height={240}
        onRowClick={(row) => selectPressing(row)}
      />

      {selected && (
        <>
          <h2>
            Contents for{' '}
            {formatCell(selected.catalog_number) ||
              formatCell(selected.canonical_title) ||
              `#${selected.pressing_reference_id}`}
            {loadingContents ? <span className="muted small"> · Loading…</span> : null}
          </h2>
          {chips.length > 0 && (
            <div className="stat-row">
              {chips.map((item) => (
                <div key={item.label} className="stat-chip">
                  <span className="muted small">{item.label}</span>
                  <strong>{formatCell(item.value)}</strong>
                </div>
              ))}
            </div>
          )}
          <DataGrid rows={rows} columns={contentColumns} height={360} />
        </>
      )}
    </div>
  )
}
