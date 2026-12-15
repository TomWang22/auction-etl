import { useEffect, useMemo, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { useAuthUser, userLabel } from '../lib/auth'
import { extractRows, formatCell } from '../lib/rows'

const profileColumns: ColDef[] = [
  { field: 'component_code', headerName: 'Component', width: 140 },
  { field: 'display_name', headerName: 'Name', width: 180 },
  { field: 'enabled', headerName: 'Enabled', width: 100, valueFormatter: (p) => (p.value ? 'yes' : 'no') },
  { field: 'field_group', headerName: 'Group', width: 180 },
  { field: 'sort_order', headerName: 'Sort', width: 90 },
  { field: 'persisted', headerName: 'Persisted', width: 100, valueFormatter: (p) => (p.value ? 'yes' : 'no') },
  { field: 'notes', headerName: 'Notes', width: 240, tooltipValueGetter: (p) => formatCell(p.value) },
]

export default function MediaRulesPage() {
  const user = useAuthUser()
  const isAdmin = Boolean(user?.is_system_admin)
  const [types, setTypes] = useState<string[]>([])
  const [mediaType, setMediaType] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [drafts, setDrafts] = useState<Record<string, Row>>({})
  const [editCode, setEditCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState<Row | null>(null)
  const [token, setToken] = useState('')
  const [reason, setReason] = useState('')

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson('/api/library/media-types')
      .then((payload) => {
        if (cancelled) return
        const list = extractRows(payload)
          .rows.map((row) => String(row.media_type || ''))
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

  function reloadProfile(type: string) {
    setLoading(true)
    setError(null)
    return fetchJson(`/api/library/media-profiles/${encodeURIComponent(type)}`)
      .then((payload) => {
        setRows(extractRows(payload).rows)
        setDrafts({})
        setPreview(null)
        setToken('')
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    if (!mediaType) {
      setRows([])
      return
    }
    void reloadProfile(mediaType)
  }, [mediaType])

  const displayRows = useMemo(
    () =>
      rows.map((row) => {
        const code = String(row.component_code || '')
        return drafts[code] ? { ...row, ...drafts[code] } : row
      }),
    [rows, drafts],
  )

  const editRow = useMemo(() => {
    const code = editCode || String(displayRows[0]?.component_code || '')
    return displayRows.find((row) => String(row.component_code) === code) || null
  }, [displayRows, editCode])

  function updateDraft(code: string, patch: Partial<Row>) {
    const base = displayRows.find((row) => String(row.component_code) === code)
    if (!base) return
    setDrafts((current) => ({
      ...current,
      [code]: {
        ...base,
        ...(current[code] || {}),
        ...patch,
        component_code: code,
      },
    }))
    setPreview(null)
    setToken('')
  }

  async function runPreview() {
    if (!mediaType) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      const result = await fetchJson<Row>(
        `/api/library/media-profiles/${encodeURIComponent(mediaType)}/preview`,
        {
          method: 'POST',
          body: JSON.stringify({ rows: displayRows }),
        },
      )
      setPreview(result)
      setToken(String(result.confirmation_token || ''))
      setStatus(
        result.ready
          ? 'Preview ready — confirm token and reason, then apply.'
          : `Preview ${String(result.status || 'blocked')}.`,
      )
    } catch (e) {
      setPreview(null)
      setError(e instanceof Error ? e.message : 'Preview failed')
    } finally {
      setBusy(false)
    }
  }

  async function runApply() {
    if (!mediaType || !preview) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      const result = await fetchJson<Row>(
        `/api/library/media-profiles/${encodeURIComponent(mediaType)}/apply`,
        {
          method: 'POST',
          body: JSON.stringify({
            rows: displayRows,
            actor: userLabel(user) || 'react-ui',
            reason: reason.trim(),
            confirmation_token: token.trim(),
          }),
        },
      )
      setStatus(
        `Media profile applied: ${Number(result.applied_operation_count || 0)} mutation(s).`,
      )
      setPreview(null)
      setToken('')
      setReason('')
      await reloadProfile(mediaType)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Apply failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <h1>Media rules & defaults</h1>
        <p className="muted">
          Expected component behavior for LPs, CDs, cassettes, DVDs, and other media.
          {isAdmin
            ? ' System admins can preview and apply profile changes.'
            : ' Browse-only for non-admins.'}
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
      {status && <p className="ok">{status}</p>}
      <DataGrid rows={displayRows} columns={profileColumns} height={isAdmin ? 320 : 520} />

      {isAdmin && editRow && (
        <section className="refresh-status">
          <div className="refresh-status-head">
            <h2>Review media profile</h2>
            <p className="muted small">
              Toggle enabled components, adjust group/sort/notes, then preview and apply.
            </p>
          </div>
          <div className="toolbar" style={{ flexWrap: 'wrap', gap: '0.55rem' }}>
            <label className="field">
              <span>Component</span>
              <select
                value={String(editRow.component_code || '')}
                onChange={(e) => setEditCode(e.target.value)}
              >
                {displayRows.map((row) => (
                  <option key={String(row.component_code)} value={String(row.component_code)}>
                    {String(row.component_code)} · {String(row.display_name || '')}
                  </option>
                ))}
              </select>
            </label>
            <label className="check-inline">
              <input
                type="checkbox"
                checked={Boolean(editRow.enabled)}
                onChange={(e) =>
                  updateDraft(String(editRow.component_code), { enabled: e.target.checked })
                }
              />
              Enabled
            </label>
            <label className="field">
              <span>Field group</span>
              <input
                value={String(editRow.field_group || '')}
                onChange={(e) =>
                  updateDraft(String(editRow.component_code), { field_group: e.target.value })
                }
              />
            </label>
            <label className="field">
              <span>Sort</span>
              <input
                type="number"
                value={Number(editRow.sort_order || 1000)}
                onChange={(e) =>
                  updateDraft(String(editRow.component_code), {
                    sort_order: Number(e.target.value) || 1000,
                  })
                }
                style={{ width: 90 }}
              />
            </label>
            <label className="field">
              <span>Notes</span>
              <input
                value={String(editRow.notes || '')}
                onChange={(e) =>
                  updateDraft(String(editRow.component_code), { notes: e.target.value })
                }
              />
            </label>
            <button
              type="button"
              className="btn"
              disabled={busy || Object.keys(drafts).length === 0}
              onClick={() => void runPreview()}
            >
              {busy ? 'Working…' : 'Preview changes'}
            </button>
          </div>

          {preview && (
            <>
              <div className="stat-row">
                <div className="stat-chip">
                  <span className="muted small">Preview status</span>
                  <strong>{String(preview.status || '—')}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Operations</span>
                  <strong>
                    {Array.isArray(preview.operations) ? preview.operations.length : 0}
                  </strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Ready</span>
                  <strong>{preview.ready ? 'yes' : 'no'}</strong>
                </div>
              </div>
              {Array.isArray(preview.blockers) && preview.blockers.length > 0 && (
                <p className="error">{preview.blockers.map(String).join(' · ')}</p>
              )}
              <p className="muted small">
                Confirmation token: <code>{String(preview.confirmation_token || '')}</code>
              </p>
              <label className="field">
                <span>Reason</span>
                <textarea
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  rows={2}
                  placeholder="Why this media profile is changing…"
                />
              </label>
              <label className="field">
                <span>Confirmation token</span>
                <input value={token} onChange={(e) => setToken(e.target.value)} />
              </label>
              <div className="toolbar">
                <button
                  type="button"
                  className="btn primary"
                  disabled={busy || !preview.ready || !reason.trim() || !token.trim()}
                  onClick={() => void runApply()}
                >
                  Apply reviewed media profile
                </button>
              </div>
            </>
          )}
        </section>
      )}
    </div>
  )
}
