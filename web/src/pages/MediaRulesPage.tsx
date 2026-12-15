import { useEffect, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const profileColumns: ColDef[] = [
  { field: 'component_code', headerName: 'Component', width: 140 },
  { field: 'display_name', headerName: 'Name', width: 180 },
  { field: 'field_group', headerName: 'Group', width: 120 },
  { field: 'default_expectation_state', headerName: 'Default state', width: 140 },
  { field: 'default_expected_quantity', headerName: 'Default qty', width: 110 },
  { field: 'required_by_default', headerName: 'Required', width: 100, valueFormatter: (p) => (p.value ? 'yes' : 'no') },
  { field: 'notes', headerName: 'Notes', width: 240, tooltipValueGetter: (p) => formatCell(p.value) },
]

export default function MediaRulesPage() {
  const [types, setTypes] = useState<string[]>([])
  const [mediaType, setMediaType] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson('/api/library/media-types')
      .then((payload) => {
        if (cancelled) return
        const list = extractRows(payload).rows
          .map((row) => String(row.media_type || ''))
          .filter(Boolean)
        setTypes(list)
        setMediaType((current) => current || list[0] || '')
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!mediaType) {
      setRows([])
      return
    }
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson(`/api/library/media-profiles/${encodeURIComponent(mediaType)}`)
      .then((payload) => {
        if (!cancelled) setRows(extractRows(payload).rows)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [mediaType])

  return (
    <div className="page">
      <header className="page-head">
        <h1>Media rules & defaults</h1>
        <p className="muted">
          Expected component behavior for LPs, CDs, cassettes, DVDs, and other media.
        </p>
      </header>

      <div className="toolbar">
        <label className="muted small" htmlFor="media-type">
          Media type
        </label>
        <select
          id="media-type"
          value={mediaType}
          onChange={(e) => setMediaType(e.target.value)}
        >
          {types.map((value) => (
            <option key={value} value={value}>
              {value}
            </option>
          ))}
        </select>
        <span className="muted small">{loading ? 'Loading…' : `${rows.length} components`}</span>
      </div>

      {error && <p className="error">{error}</p>}
      <DataGrid rows={rows} columns={profileColumns} height={520} />
    </div>
  )
}
