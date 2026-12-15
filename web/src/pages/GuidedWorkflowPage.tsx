import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { downloadUrl, fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { useAuthUser, userLabel } from '../lib/auth'
import { extractRows, formatCell } from '../lib/rows'

const auditColumns: ColDef[] = [
  { field: 'created_at', headerName: 'When', width: 180, valueFormatter: (p) => formatCell(p.value) },
  { field: 'entity_type', headerName: 'Entity', width: 200 },
  { field: 'action', headerName: 'Action', width: 120 },
  { field: 'actor', headerName: 'Actor', width: 140 },
  {
    field: 'reason',
    headerName: 'Reason',
    flex: 1,
    minWidth: 200,
    tooltipValueGetter: (p) => formatCell(p.value),
  },
  { field: 'batch_id', headerName: 'Batch', width: 220 },
]

const WORK_TYPES = ['CONDITION', 'ANALYSIS_FACTOR'] as const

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
  const user = useAuthUser()
  const isAdmin = Boolean(user?.is_system_admin)
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [total, setTotal] = useState(0)
  const [selected, setSelected] = useState<Row | null>(null)
  const [progress, setProgress] = useState<Row | null>(null)
  const [auditRows, setAuditRows] = useState<Row[]>([])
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

  const pressingId = Number(selected?.pressing_id || 0)

  useEffect(() => {
    if (!pressingId) {
      setProgress(null)
      setAuditRows([])
      return
    }
    let cancelled = false
    Promise.all([
      fetchJson<Row>(`/api/library/cohorts/${pressingId}/progress`),
      fetchJson<Row>(`/api/library/cohorts/${pressingId}/audit${qs({ limit: 200 })}`),
    ])
      .then(([progressPayload, auditPayload]) => {
        if (cancelled) return
        setProgress(progressPayload)
        const reference = Array.isArray(auditPayload.reference_events)
          ? (auditPayload.reference_events as Row[])
          : []
        const normalization = Array.isArray(auditPayload.normalization_events)
          ? (auditPayload.normalization_events as Row[])
          : []
        setAuditRows(
          [...reference, ...normalization].sort((a, b) =>
            String(b.created_at || '').localeCompare(String(a.created_at || '')),
          ),
        )
      })
      .catch((e: Error) => {
        if (!cancelled) {
          setProgress(null)
          setAuditRows([])
          setError(e.message)
        }
      })
    return () => {
      cancelled = true
    }
  }, [pressingId])

  function onSearch(e: FormEvent) {
    e.preventDefault()
    setQuery(q.trim())
  }

  async function downloadWorksheet() {
    if (!pressingId) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      const name = `pressing-${pressingId}-${workType.toLowerCase()}.csv`
      await downloadUrl(
        `/api/library/cohorts/${pressingId}/workbook.csv${qs({ work_type: workType })}`,
        name,
        'text/csv',
      )
      setStatus(`Downloaded ${name}`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Download failed')
    } finally {
      setBusy(false)
    }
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
          ? 'Cohort worksheet preview passed — confirm and apply.'
          : 'Cohort worksheet preview has errors.',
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
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Apply failed')
    } finally {
      setBusy(false)
    }
  }

  const previewRows = Array.isArray(preview?.rows) ? (preview?.rows as Row[]) : []
  const previewErrors = Array.isArray(preview?.errors) ? (preview?.errors as unknown[]) : []
  const stageRows = Array.isArray(progress?.stages) ? (progress?.stages as Row[]) : []

  return (
    <div className="page">
      <header className="page-head">
        <h1>Guided pressing workflow</h1>
        <p className="muted">
          Exact-pressing cohorts for identity, evidence, completeness, condition, and readiness
          work. Select a cohort for stage progress and worksheet export.
          {isAdmin
            ? ' System admins can preview/apply CONDITION or ANALYSIS_FACTOR batches.'
            : ' Write-back stays admin-only. Full interactive stages 3–5 / 8–11 remain on Streamlit.'}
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
      {status && <p className="ok">{status}</p>}
      <DataGrid
        rows={rows}
        columns={columns}
        height={selected ? 360 : 560}
        onRowClick={(row) => {
          setSelected(row)
          setPreview(null)
          setConfirm(false)
          setStatus(null)
        }}
      />

      {selected && pressingId > 0 && (
        <section className="refresh-status">
          <div className="refresh-status-head">
            <h2>
              Cohort · pressing {pressingId}
              {selected.display_artist || selected.display_title
                ? ` · ${String(selected.display_artist || '')} — ${String(
                    selected.display_title || '',
                  )}`
                : ''}
            </h2>
            <p className="muted small">
              Stage progress for the eleven Guided steps, plus CONDITION / ANALYSIS_FACTOR
              worksheet download
              {isAdmin ? ' and admin apply.' : '.'}
            </p>
          </div>

          {progress && (
            <div className="stat-row">
              <div className="stat-chip">
                <span className="muted small">Stages complete</span>
                <strong>
                  {Number(progress.completed_stages || 0)}/{stageRows.length || 11}
                </strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">Listings</span>
                <strong>{Number(progress.listing_count || 0).toLocaleString()}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">Ready</span>
                <strong>{Number(progress.ready_listings || 0).toLocaleString()}</strong>
              </div>
            </div>
          )}
          {stageRows.length > 0 && (
            <DataGrid
              rows={stageRows}
              columns={[
                { field: 'stage', headerName: '#', width: 70 },
                { field: 'name', headerName: 'Stage', width: 260 },
                {
                  field: 'complete',
                  headerName: 'Done',
                  width: 90,
                  valueFormatter: (p) => (p.value ? 'yes' : ''),
                },
                {
                  field: 'detail',
                  headerName: 'Detail',
                  flex: 1,
                  minWidth: 220,
                  tooltipValueGetter: (p) => formatCell(p.value),
                },
              ]}
              height={280}
            />
          )}

          <div className="toolbar" style={{ flexWrap: 'wrap', gap: '0.55rem' }}>
            <Link className="btn" to={`/pressing-contents?pressing_id=${pressingId}`}>
              Completeness reference
            </Link>
            <Link className="btn" to="/normalize">
              Normalize queue
            </Link>
            <Link className="btn" to="/scoring-rules">
              Scoring rules
            </Link>
            <Link className="btn" to="/record-maintenance">
              Record maintenance
            </Link>
            <Link className="btn" to="/sales-by-pressing">
              Sales by pressing
            </Link>
            <span className="muted small">
              Evidence, listing observations, and comparable review editors stay on Streamlit.
            </span>
          </div>

          <h3>Cohort worksheet</h3>
          <p className="muted small">
            Download the cohort-scoped CSV, set apply=TRUE only on approved rows, then preview and
            apply.
          </p>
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
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => void downloadWorksheet()}
            >
              Download worksheet
            </button>
            {isAdmin && (
              <>
                <label className="field">
                  <span>Reviewed CSV</span>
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
              </>
            )}
          </div>

          {isAdmin && preview && (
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
              {previewRows.length > 0 && <DataGrid rows={previewRows} height={220} />}
              <label className="field">
                <span>Reason</span>
                <textarea
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  rows={2}
                  placeholder="Reason for this cohort batch…"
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
                  Apply approved cohort batch
                </button>
              </div>
            </>
          )}

          <h3>Cohort audit</h3>
          <p className="muted small">
            Recent reference and normalization audit events tied to this pressing and its assigned
            listings.
          </p>
          <DataGrid rows={auditRows} columns={auditColumns} height={240} />
        </section>
      )}
    </div>
  )
}
