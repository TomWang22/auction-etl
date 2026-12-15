import { useEffect, useMemo, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const assignmentColumns: ColDef[] = [
  { field: 'marketplace', headerName: 'Marketplace', width: 130 },
  { field: 'listing_id', headerName: 'Listing', width: 140 },
  { field: 'catalog_number', headerName: 'Catalog #', width: 130 },
  { field: 'media_type', headerName: 'Media', width: 90 },
  { field: 'pressing_id', headerName: 'Pressing', width: 100 },
  {
    field: 'display_artist',
    headerName: 'Artist',
    width: 160,
    valueGetter: (p) => p.data?.display_artist || p.data?.artist || '',
  },
  {
    field: 'display_title',
    headerName: 'Title',
    width: 240,
    valueGetter: (p) => p.data?.display_title || p.data?.title || '',
  },
]

const snapshotColumns: ColDef[] = [
  { field: 'created_at', headerName: 'Captured', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'listing_id', headerName: 'Listing', width: 140 },
  { field: 'pressing_id', headerName: 'Pressing', width: 100 },
  { field: 'completeness_status', headerName: 'Status', width: 130 },
  { field: 'id', headerName: 'Snapshot', width: 100 },
]

export default function CompletenessHistoryPage() {
  const [stats, setStats] = useState<Row>({})
  const [assignments, setAssignments] = useState<Row[]>([])
  const [selected, setSelected] = useState<Row | null>(null)
  const [snapshots, setSnapshots] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [loadingSnapshots, setLoadingSnapshots] = useState(false)

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    Promise.all([
      fetchJson<Row>('/api/library/completeness/history'),
      fetchJson('/api/library/completeness/history/assignments?limit=400'),
    ])
      .then(([coverage, list]) => {
        if (cancelled) return
        setStats((coverage.stats as Row) || {})
        setAssignments(extractRows(list).rows)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    if (!selected?.marketplace || !selected?.listing_id) {
      setSnapshots([])
      return
    }
    let cancelled = false
    setLoadingSnapshots(true)
    fetchJson(
      `/api/library/completeness/history/snapshots${qs({
        marketplace: String(selected.marketplace),
        listing_id: String(selected.listing_id),
        limit: 50,
      })}`,
    )
      .then((payload) => {
        if (!cancelled) setSnapshots(extractRows(payload).rows)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoadingSnapshots(false))
    return () => {
      cancelled = true
    }
  }, [selected])

  const summary = useMemo(
    () => [
      { label: 'Assigned listings', value: stats.assigned_listings },
      { label: 'Listings with snapshots', value: stats.listings_with_snapshots },
      { label: 'Snapshot rows', value: stats.snapshot_rows },
    ],
    [stats],
  )

  return (
    <div className="page">
      <header className="page-head">
        <h1>Completeness history</h1>
        <p className="muted">
          Historical completeness snapshots and how pressing assessments changed over time.
        </p>
      </header>

      <div className="stat-row">
        {summary.map((item) => (
          <div key={item.label} className="stat-chip">
            <span className="muted small">{item.label}</span>
            <strong>{formatCell(item.value)}</strong>
          </div>
        ))}
        {loading && <span className="muted small">Loading…</span>}
      </div>

      {error && <p className="error">{error}</p>}

      <h2>Assigned listings</h2>
      <p className="muted small">Select a row to load its snapshots.</p>
      <DataGrid
        rows={assignments}
        columns={assignmentColumns}
        height={280}
        onRowClick={(row) => setSelected(row)}
      />

      <h2>
        Snapshots
        {selected ? (
          <span className="muted small">
            {' '}
            · {String(selected.marketplace)} / {String(selected.listing_id)}
            {loadingSnapshots ? ' · Loading…' : ''}
          </span>
        ) : null}
      </h2>
      <DataGrid rows={snapshots} columns={snapshotColumns} height={280} />
    </div>
  )
}
