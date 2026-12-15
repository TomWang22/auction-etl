import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { useAuthUser, userLabel } from '../lib/auth'
import { extractRows, formatCell } from '../lib/rows'

const WORK_TYPES = ['CONDITION', 'ANALYSIS_FACTOR'] as const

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
  const user = useAuthUser()
  const isAdmin = Boolean(user?.is_system_admin)
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [batches, setBatches] = useState<Row[]>([])
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [workType, setWorkType] = useState<(typeof WORK_TYPES)[number]>('CONDITION')
  const [csvText, setCsvText] = useState('')
  const [filename, setFilename] = useState('')
  const [preview, setPreview] = useState<Row | null>(null)
  const [reason, setReason] = useState('')
  const [confirm, setConfirm] = useState(false)

  async function load() {
    setLoading(true)
    setError(null)
    try {
      const payload = await fetchJson<Row>(
        `/api/library/normalize/queue${qs({ q: query, limit: 400 })}`,
      )
      setRows(extractRows(payload).rows)
      setBatches(Array.isArray(payload.batches) ? (payload.batches as Row[]) : [])
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [query])

  function onSearch(e: FormEvent) {
    e.preventDefault()
    setQuery(q.trim())
  }

  async function onFile(file: File | null) {
    if (!file) return
    const text = await file.text()
    setCsvText(text)
    setFilename(file.name)
    setPreview(null)
    setConfirm(false)
  }

  async function runPreview() {
    if (!csvText.trim()) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      const result = await fetchJson<Row>('/api/library/normalize/preview', {
        method: 'POST',
        body: JSON.stringify({
          work_type: workType,
          csv_text: csvText,
          filename: filename || undefined,
        }),
      })
      setPreview(result)
      setStatus(
        result.ready
          ? 'Worksheet preview passed — confirm and apply.'
          : 'Worksheet preview has errors.',
      )
    } catch (e) {
      setPreview(null)
      setError(e instanceof Error ? e.message : 'Preview failed')
    } finally {
      setBusy(false)
    }
  }

  async function runApply() {
    if (!preview?.ready || !csvText.trim() || !reason.trim() || !confirm) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      const result = await fetchJson<Row>('/api/library/normalize/apply', {
        method: 'POST',
        body: JSON.stringify({
          work_type: workType,
          csv_text: csvText,
          filename: filename || undefined,
          actor: userLabel(user) || 'react-ui',
          reason: reason.trim(),
          confirm: true,
        }),
      })
      setStatus(
        `Batch completed: ${String(result.batch_id || '—')} · ${Number(
          result.applied_rows || 0,
        ).toLocaleString()} rows.`,
      )
      setPreview(null)
      setCsvText('')
      setFilename('')
      setReason('')
      setConfirm(false)
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Apply failed')
    } finally {
      setBusy(false)
    }
  }

  const previewRows = Array.isArray(preview?.rows) ? (preview?.rows as Row[]) : []
  const previewErrors = Array.isArray(preview?.errors) ? (preview?.errors as unknown[]) : []

  return (
    <div className="page">
      <header className="page-head">
        <h1>Normalize & clean data</h1>
        <p className="muted">
          Prioritized cleanup queue and recent normalization batches.
          {isAdmin
            ? ' System admins can preview/apply CONDITION and ANALYSIS_FACTOR worksheets.'
            : ' Write-back stays admin-only.'}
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
      {status && <p className="ok">{status}</p>}
      <DataGrid rows={rows} columns={queueColumns} height={280} />

      {isAdmin && (
        <section className="refresh-status">
          <div className="refresh-status-head">
            <h2>Bulk worksheet apply</h2>
            <p className="muted small">
              Upload an edited CSV (set apply=TRUE only on rows that should write). Unedited template
              rows are ignored.
            </p>
          </div>
          <div className="toolbar" style={{ flexWrap: 'wrap', gap: '0.55rem' }}>
            <label className="field">
              <span>Work type</span>
              <select
                value={workType}
                onChange={(e) => {
                  setWorkType(e.target.value as (typeof WORK_TYPES)[number])
                  setPreview(null)
                  setConfirm(false)
                }}
              >
                {WORK_TYPES.map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Worksheet CSV</span>
              <input
                type="file"
                accept=".csv,text/csv"
                onChange={(e) => void onFile(e.target.files?.[0] || null)}
              />
            </label>
            <button
              type="button"
              className="btn"
              disabled={busy || !csvText.trim()}
              onClick={() => void runPreview()}
            >
              {busy ? 'Working…' : 'Preview worksheet'}
            </button>
            {filename && <span className="muted small">{filename}</span>}
          </div>

          {preview && (
            <>
              <div className="stat-row">
                <div className="stat-chip">
                  <span className="muted small">Ready</span>
                  <strong>{preview.ready ? 'yes' : 'no'}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Requested rows</span>
                  <strong>{Number(preview.requested_rows || 0).toLocaleString()}</strong>
                </div>
              </div>
              {previewErrors.length > 0 && (
                <p className="error">{previewErrors.map(String).join(' · ')}</p>
              )}
              {previewRows.length > 0 && (
                <DataGrid rows={previewRows} height={220} />
              )}
              <label className="field">
                <span>Reason</span>
                <textarea
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  rows={2}
                  placeholder="Reason for this batch…"
                />
              </label>
              <label className="check-inline">
                <input
                  type="checkbox"
                  checked={confirm}
                  onChange={(e) => setConfirm(e.target.checked)}
                />
                I reviewed this preview and approve the atomic write
              </label>
              <div className="toolbar">
                <button
                  type="button"
                  className="btn primary"
                  disabled={busy || !preview.ready || !reason.trim() || !confirm}
                  onClick={() => void runApply()}
                >
                  Apply approved batch
                </button>
              </div>
            </>
          )}
        </section>
      )}

      <h2>Recent batches</h2>
      <DataGrid rows={batches} columns={batchColumns} height={240} />
    </div>
  )
}