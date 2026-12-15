import { useEffect, useMemo, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { useAuthUser, userLabel } from '../lib/auth'
import { formatCell } from '../lib/rows'

const batchColumns: ColDef[] = [
  { field: 'id', headerName: 'Batch', width: 280 },
  { field: 'status', headerName: 'Status', width: 120 },
  { field: 'created_at', headerName: 'Created', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'created_by', headerName: 'By', width: 140 },
  { field: 'recorded_row_outcomes', headerName: 'Outcomes', width: 110 },
  { field: 'source_key', headerName: 'Source', width: 140 },
]

const eventColumns: ColDef[] = [
  { field: 'created_at', headerName: 'When', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'entity_type', headerName: 'Entity', width: 200 },
  { field: 'action', headerName: 'Action', width: 120 },
  {
    field: 'restorable',
    headerName: 'Restorable',
    width: 110,
    valueFormatter: (p) => (p.value ? 'yes' : ''),
  },
  { field: 'actor', headerName: 'Actor', width: 140 },
  { field: 'reason', headerName: 'Reason', width: 260, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'batch_id', headerName: 'Batch', width: 220 },
]

export default function RecordMaintenancePage() {
  const user = useAuthUser()
  const isAdmin = Boolean(user?.is_system_admin)
  const [batches, setBatches] = useState<Row[]>([])
  const [events, setEvents] = useState<Row[]>([])
  const [stats, setStats] = useState<Row>({})
  const [selected, setSelected] = useState<Row | null>(null)
  const [reason, setReason] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)

  async function load() {
    setLoading(true)
    setError(null)
    try {
      const payload = await fetchJson<Row>('/api/library/record-maintenance?limit=100')
      setBatches(Array.isArray(payload.batches) ? (payload.batches as Row[]) : [])
      setEvents(Array.isArray(payload.events) ? (payload.events as Row[]) : [])
      setStats((payload.stats as Row) || {})
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  const chips = useMemo(
    () => [
      { label: 'Bulk batches', value: stats.bulk_batches },
      { label: 'Audit events', value: stats.audit_events },
      { label: 'Restorable', value: stats.restorable_events },
    ],
    [stats],
  )

  async function runRestore() {
    const eventId = Number(selected?.id || 0)
    if (!eventId || !reason.trim() || !confirm) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      await fetchJson('/api/library/record-maintenance/restore', {
        method: 'POST',
        body: JSON.stringify({
          audit_event_id: eventId,
          actor: userLabel(user) || 'react-ui',
          reason: reason.trim(),
          confirm: true,
        }),
      })
      setStatus(`Restored audit event #${eventId}.`)
      setSelected(null)
      setReason('')
      setConfirm(false)
      await load()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <h1>Advanced record maintenance</h1>
        <p className="muted">
          Audited bulk-import batches and recent reference audit events.
          {isAdmin
            ? ' System admins can restore pressing-component expectation after-states.'
            : ' Restores stay admin-only.'}
        </p>
      </header>

      <div className="stat-row">
        {chips.map((item) => (
          <div key={item.label} className="stat-chip">
            <span className="muted small">{item.label}</span>
            <strong>{formatCell(item.value)}</strong>
          </div>
        ))}
        {loading && <span className="muted small">Loading…</span>}
      </div>

      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}

      <h2>Bulk batches</h2>
      <DataGrid rows={batches} columns={batchColumns} height={240} />

      <h2>Audit events</h2>
      <p className="muted small">
        Select a restorable pressing-component event to review its after-state.
      </p>
      <DataGrid
        rows={events}
        columns={eventColumns}
        height={280}
        onRowClick={(row) => {
          setSelected(row)
          setConfirm(false)
        }}
      />

      {isAdmin && selected && (
        <section className="refresh-status">
          <div className="refresh-status-head">
            <h2>Restore reference event</h2>
            <p className="muted small">
              Event #{String(selected.id)} · {String(selected.entity_type)} ·{' '}
              {String(selected.action)}
              {selected.restorable ? '' : ' · not restorable'}
            </p>
          </div>
          {selected.restorable && selected.after_state != null ? (
            <>
              <pre className="eval-json">{JSON.stringify(selected.after_state, null, 2)}</pre>
              <label className="field">
                <span>Reason</span>
                <textarea
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  rows={2}
                  placeholder="Why this after-state is being restored…"
                />
              </label>
              <label className="check-inline">
                <input
                  type="checkbox"
                  checked={confirm}
                  onChange={(e) => setConfirm(e.target.checked)}
                />
                I reviewed the after-state and want to restore it
              </label>
              <div className="toolbar">
                <button
                  type="button"
                  className="btn primary"
                  disabled={busy || !reason.trim() || !confirm}
                  onClick={() => void runRestore()}
                >
                  {busy ? 'Restoring…' : 'Restore after-state'}
                </button>
              </div>
            </>
          ) : (
            <p className="muted small">
              Only PRESSING_COMPONENT_EXPECTATION events with an after-state can be restored here.
            </p>
          )}
        </section>
      )}
    </div>
  )
}
