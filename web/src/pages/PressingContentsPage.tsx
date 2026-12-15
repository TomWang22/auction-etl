import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef } from 'ag-grid-community'
import { useSearchParams } from 'react-router-dom'
import DataGrid from '../components/DataGrid'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { useAuthUser, userLabel } from '../lib/auth'
import { extractRows, formatCell } from '../lib/rows'

const EXPECTATION_STATES = ['UNKNOWN', 'REQUIRED', 'NOT_INCLUDED'] as const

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

function rowKey(row: Row): string {
  return `${String(row.component_code || '')}::${String(row.variant_key || '')}`
}

export default function PressingContentsPage() {
  const user = useAuthUser()
  const isAdmin = Boolean(user?.is_system_admin)
  const [searchParams, setSearchParams] = useSearchParams()
  const deepLinkId = Number(searchParams.get('pressing_id') || 0) || null
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [pressings, setPressings] = useState<Row[]>([])
  const [selected, setSelected] = useState<Row | null>(null)
  const [summary, setSummary] = useState<Row>({})
  const [rows, setRows] = useState<Row[]>([])
  const [drafts, setDrafts] = useState<Record<string, { expectation_state: string; expected_quantity: number }>>(
    {},
  )
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [loadingContents, setLoadingContents] = useState(false)
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState<Row | null>(null)
  const [token, setToken] = useState('')
  const [reason, setReason] = useState('')
  const [scopeConfirmed, setScopeConfirmed] = useState(false)
  const [editCode, setEditCode] = useState('')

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

  function reloadContents(id: number | string) {
    setLoadingContents(true)
    setError(null)
    return fetchJson<Row>(`/api/library/pressing-contents/${encodeURIComponent(String(id))}`)
      .then((payload) => {
        setSummary((payload.summary as Row) || {})
        setRows(extractRows(payload).rows)
        setDrafts({})
        setPreview(null)
        setToken('')
        setScopeConfirmed(false)
      })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoadingContents(false))
  }

  useEffect(() => {
    const id = selected?.pressing_reference_id
    if (id == null || id === '') {
      setRows([])
      setSummary({})
      setDrafts({})
      setPreview(null)
      return
    }
    void reloadContents(String(id))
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

  const dirtyRows = useMemo(() => {
    const out: Row[] = []
    for (const row of rows) {
      const key = rowKey(row)
      const draft = drafts[key]
      if (!draft) continue
      const state = String(row.expectation_state || 'UNKNOWN')
      const qty = Number(row.expected_quantity || 0)
      if (draft.expectation_state === state && draft.expected_quantity === qty) continue
      out.push({
        action: 'UPSERT',
        component_code: row.component_code,
        variant_key: row.variant_key || '',
        variant_label: row.variant_label ?? null,
        expectation_state: draft.expectation_state,
        expected_quantity: draft.expected_quantity,
        evidence_source: row.evidence_source ?? null,
        confidence: row.confidence ?? null,
        notes: row.notes ?? null,
      })
    }
    return out
  }, [rows, drafts])

  const editRow = useMemo(
    () => rows.find((row) => rowKey(row) === editCode) || rows[0] || null,
    [rows, editCode],
  )
  const editDraft = editRow
    ? drafts[rowKey(editRow)] || {
        expectation_state: String(editRow.expectation_state || 'UNKNOWN'),
        expected_quantity: Number(editRow.expected_quantity || 1),
      }
    : null

  function updateDraft(
    row: Row,
    patch: Partial<{ expectation_state: string; expected_quantity: number }>,
  ) {
    const key = rowKey(row)
    setDrafts((current) => {
      const base = current[key] || {
        expectation_state: String(row.expectation_state || 'UNKNOWN'),
        expected_quantity: Number(row.expected_quantity || 1),
      }
      return {
        ...current,
        [key]: {
          expectation_state: patch.expectation_state ?? base.expectation_state,
          expected_quantity: patch.expected_quantity ?? base.expected_quantity,
        },
      }
    })
    setPreview(null)
    setToken('')
    setScopeConfirmed(false)
  }

  async function runPreview() {
    const id = Number(selected?.pressing_reference_id || 0)
    if (!id || dirtyRows.length === 0) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      const result = await fetchJson<Row>(
        `/api/library/pressing-contents/${encodeURIComponent(String(id))}/preview`,
        {
          method: 'POST',
          body: JSON.stringify({ rows: dirtyRows }),
        },
      )
      setPreview(result)
      setToken(String(result.confirmation_token || ''))
      setStatus(
        result.ready
          ? 'Preview ready — confirm scope and token, then apply.'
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
    const id = Number(selected?.pressing_reference_id || 0)
    if (!id || !preview || dirtyRows.length === 0) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      const catalog =
        String(preview.catalog_number || selected?.catalog_number || '').trim() ||
        String(id)
      await fetchJson(`/api/library/pressing-contents/${encodeURIComponent(String(id))}/apply`, {
        method: 'POST',
        body: JSON.stringify({
          rows: dirtyRows,
          actor: userLabel(user) || 'react-ui',
          reason: reason.trim(),
          confirmation_token: token.trim(),
          confirmed_catalog: catalog,
          scope_confirmed: true,
        }),
      })
      setStatus('Master reference changes applied.')
      setPreview(null)
      setToken('')
      setReason('')
      setScopeConfirmed(false)
      await reloadContents(id)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Apply failed')
    } finally {
      setBusy(false)
    }
  }

  const catalogLabel =
    formatCell(selected?.catalog_number) ||
    formatCell(preview?.catalog_number) ||
    `#${selected?.pressing_reference_id || ''}`

  return (
    <div className="page">
      <header className="page-head">
        <h1>Edit pressing contents</h1>
        <p className="muted">
          Components and quantities expected for an exact physical pressing.
          {isAdmin
            ? ' System admins can preview and apply master-reference changes.'
            : ' Browse-only for non-admins.'}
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
      {status && <p className="ok">{status}</p>}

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
          <DataGrid rows={rows} columns={contentColumns} height={280} />

          {isAdmin && editRow && editDraft && (
            <section className="refresh-status">
              <div className="refresh-status-head">
                <h3>Review master reference</h3>
                <p className="muted small">
                  Edit expectation + quantity, preview with a confirmation token, then apply. Evidence
                  and confidence round-trip from the loaded row.
                </p>
              </div>
              <div className="toolbar" style={{ flexWrap: 'wrap', gap: '0.55rem' }}>
                <label className="field">
                  <span>Component</span>
                  <select
                    value={editCode || rowKey(editRow)}
                    onChange={(e) => setEditCode(e.target.value)}
                  >
                    {rows.map((row) => (
                      <option key={rowKey(row)} value={rowKey(row)}>
                        {String(row.component_code)} · {String(row.display_name || '')}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Expectation</span>
                  <select
                    value={editDraft.expectation_state}
                    onChange={(e) =>
                      updateDraft(editRow, { expectation_state: e.target.value })
                    }
                  >
                    {EXPECTATION_STATES.map((state) => (
                      <option key={state} value={state}>
                        {state}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Qty</span>
                  <input
                    type="number"
                    min={1}
                    value={editDraft.expected_quantity}
                    onChange={(e) =>
                      updateDraft(editRow, {
                        expected_quantity: Math.max(1, Number(e.target.value) || 1),
                      })
                    }
                    style={{ width: 80 }}
                  />
                </label>
                <button
                  type="button"
                  className="btn"
                  disabled={busy || dirtyRows.length === 0}
                  onClick={() => void runPreview()}
                >
                  {busy ? 'Working…' : `Preview (${dirtyRows.length})`}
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
                        {Array.isArray(preview.operations)
                          ? preview.operations.length
                          : Number(preview.operations || 0)}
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
                  {Array.isArray(preview.warnings) && preview.warnings.length > 0 && (
                    <p className="muted small">{preview.warnings.map(String).join(' · ')}</p>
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
                      placeholder="Why this exact-pressing master is changing…"
                    />
                  </label>
                  <label className="field">
                    <span>Confirmation token</span>
                    <input value={token} onChange={(e) => setToken(e.target.value)} />
                  </label>
                  <label className="check-inline">
                    <input
                      type="checkbox"
                      checked={scopeConfirmed}
                      onChange={(e) => setScopeConfirmed(e.target.checked)}
                    />
                    Confirm exact pressing scope · {catalogLabel}
                  </label>
                  <div className="toolbar">
                    <button
                      type="button"
                      className="btn primary"
                      disabled={
                        busy ||
                        !preview.ready ||
                        !reason.trim() ||
                        !token.trim() ||
                        !scopeConfirmed
                      }
                      onClick={() => void runApply()}
                    >
                      Apply reviewed changes
                    </button>
                  </div>
                </>
              )}
            </section>
          )}
        </>
      )}
    </div>
  )
}
