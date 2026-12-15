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
  { field: 'status', headerName: 'Status', width: 130 },
  {
    field: 'required_unit_count',
    headerName: 'Required units',
    width: 120,
  },
  {
    field: 'verified_present_unit_count',
    headerName: 'Verified units',
    width: 120,
  },
  {
    field: 'missing_required_unit_count',
    headerName: 'Missing units',
    width: 120,
  },
  { field: 'id', headerName: 'Snapshot', width: 100 },
]

const timelineColumns: ColDef[] = [
  {
    field: 'occurred_at',
    headerName: 'Occurred',
    width: 180,
    valueFormatter: (p) => formatCell(p.value),
  },
  { field: 'event_type', headerName: 'Event', width: 160 },
  { field: 'status_before', headerName: 'Status before', width: 130 },
  { field: 'status_after', headerName: 'Status after', width: 130 },
  {
    field: 'previous_missing_required_unit_count',
    headerName: 'Missing before',
    width: 120,
  },
  {
    field: 'missing_required_unit_count',
    headerName: 'Missing after',
    width: 120,
  },
  { field: 'actor', headerName: 'Actor', width: 140 },
  {
    field: 'reason',
    headerName: 'Reason',
    flex: 1,
    minWidth: 180,
    tooltipValueGetter: (p) => formatCell(p.value),
  },
]

export default function CompletenessHistoryPage() {
  const [stats, setStats] = useState<Row>({})
  const [assignments, setAssignments] = useState<Row[]>([])
  const [selected, setSelected] = useState<Row | null>(null)
  const [snapshots, setSnapshots] = useState<Row[]>([])
  const [timeline, setTimeline] = useState<Row[]>([])
  const [selectedEvent, setSelectedEvent] = useState<Row | null>(null)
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
      setTimeline([])
      setSelectedEvent(null)
      return
    }
    let cancelled = false
    setLoadingSnapshots(true)
    setSelectedEvent(null)
    const params = {
      marketplace: String(selected.marketplace),
      listing_id: String(selected.listing_id),
    }
    Promise.all([
      fetchJson(`/api/library/completeness/history/snapshots${qs({ ...params, limit: 50 })}`),
      fetchJson(`/api/library/completeness/history/timeline${qs({ ...params, limit: 200 })}`),
    ])
      .then(([snapshotPayload, timelinePayload]) => {
        if (cancelled) return
        setSnapshots(extractRows(snapshotPayload).rows)
        setTimeline(extractRows(timelinePayload).rows)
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

  const latest = snapshots[0] || null
  const latestDetails = useMemo(() => {
    if (!latest) return null
    return {
      pressing_id: latest.pressing_id,
      media_type: latest.media_type,
      blocking_reasons: latest.blocking_reasons,
      missing_components: latest.missing_components,
      trigger_event: latest.trigger_event,
      actor: latest.actor,
      reason: latest.reason,
      created_at: latest.created_at,
    }
  }, [latest])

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

      {selected && (
        <section className="refresh-status">
          <div className="refresh-status-head">
            <h2>Current derived completeness</h2>
            <p className="muted small">
              Latest snapshot for {String(selected.marketplace)} / {String(selected.listing_id)}
            </p>
          </div>
          {loadingSnapshots && <p className="muted small">Loading…</p>}
          {!loadingSnapshots && !latest && (
            <p className="muted small">No derived completeness snapshot exists for this listing.</p>
          )}
          {latest && (
            <>
              <div className="stat-row">
                <div className="stat-chip">
                  <span className="muted small">Status</span>
                  <strong>{formatCell(latest.status)}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Required components</span>
                  <strong>{formatCell(latest.required_component_count)}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Required units</span>
                  <strong>{formatCell(latest.required_unit_count)}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Verified units</span>
                  <strong>{formatCell(latest.verified_present_unit_count)}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Missing units</span>
                  <strong>{formatCell(latest.missing_required_unit_count)}</strong>
                </div>
              </div>
              {latestDetails && (
                <pre className="eval-json">{JSON.stringify(latestDetails, null, 2)}</pre>
              )}
            </>
          )}
        </section>
      )}

      {selected && (
        <section className="refresh-status">
          <div className="refresh-status-head">
            <h2>Chronological change timeline</h2>
            <p className="muted small">
              Source and completeness differences for {String(selected.marketplace)} /{' '}
              {String(selected.listing_id)}
            </p>
          </div>
          {!loadingSnapshots && timeline.length === 0 && (
            <p className="muted small">No timeline event exists for this listing.</p>
          )}
          {timeline.length > 0 && (
            <>
              <DataGrid
                rows={timeline}
                columns={timelineColumns}
                height={260}
                onRowClick={(row) => setSelectedEvent(row)}
              />
              {selectedEvent && (
                <pre className="eval-json">{JSON.stringify(selectedEvent, null, 2)}</pre>
              )}
            </>
          )}
        </section>
      )}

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
