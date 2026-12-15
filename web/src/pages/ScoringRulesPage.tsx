import { useEffect, useState } from 'react'
import type { ColDef } from 'ag-grid-community'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { useAuthUser, userLabel } from '../lib/auth'
import { extractRows, formatCell } from '../lib/rows'

const columns: ColDef[] = [
  { field: 'priority', headerName: 'Priority', width: 100 },
  { field: 'rule_code', headerName: 'Rule', width: 160 },
  { field: 'active', headerName: 'Active', width: 90, valueFormatter: (p) => (p.value ? 'yes' : 'no') },
  { field: 'verdict_label', headerName: 'Verdict', width: 140 },
  { field: 'verdict_message', headerName: 'Message', width: 280, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'rule_name', headerName: 'Name', width: 180 },
  { field: 'description', headerName: 'Description', width: 260, tooltipValueGetter: (p) => formatCell(p.value) },
]

export default function ScoringRulesPage() {
  const user = useAuthUser()
  const isAdmin = Boolean(user?.is_system_admin)
  const [rows, setRows] = useState<Row[]>([])
  const [selected, setSelected] = useState<Row | null>(null)
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)

  async function load() {
    setLoading(true)
    setError(null)
    try {
      const payload = await fetchJson('/api/library/scoring-rules')
      const next = extractRows(payload).rows
      setRows(next)
      if (selected?.rule_code) {
        setSelected(
          next.find((row) => String(row.rule_code) === String(selected.rule_code)) || null,
        )
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  async function setActive(active: boolean) {
    const code = String(selected?.rule_code || '').trim()
    if (!code || !reason.trim()) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      await fetchJson(`/api/library/scoring-rules/${encodeURIComponent(code)}/active`, {
        method: 'PATCH',
        body: JSON.stringify({
          active,
          actor: userLabel(user) || 'react-ui',
          reason: reason.trim(),
        }),
      })
      setStatus(`${code} ${active ? 'activated' : 'deactivated'}.`)
      setReason('')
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
        <h1>Scoring rules</h1>
        <p className="muted">
          Explicit deterministic rules used to calculate listing and market verdicts.
          {isAdmin
            ? ' System admins can activate or deactivate a selected rule.'
            : ' Browse-only for non-admins.'}
        </p>
      </header>
      <p className="muted small">{loading ? 'Loading…' : `${rows.length} rules`}</p>
      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      <DataGrid
        rows={rows}
        columns={columns}
        height={isAdmin ? 360 : 560}
        onRowClick={(row) => setSelected(row)}
      />

      {isAdmin && (
        <section className="refresh-status">
          <div className="refresh-status-head">
            <h2>Activate / deactivate</h2>
            <p className="muted small">
              {selected
                ? `Selected ${String(selected.rule_code)} · currently ${
                    selected.active ? 'active' : 'inactive'
                  }`
                : 'Select a rule in the grid.'}
            </p>
          </div>
          <label className="field">
            <span>Reason</span>
            <textarea
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              rows={2}
              placeholder="Why this rule is flipping…"
            />
          </label>
          <div className="toolbar">
            <button
              type="button"
              className="btn primary"
              disabled={busy || !selected || !reason.trim() || Boolean(selected.active)}
              onClick={() => void setActive(true)}
            >
              Activate
            </button>
            <button
              type="button"
              className="btn"
              disabled={busy || !selected || !reason.trim() || !selected.active}
              onClick={() => void setActive(false)}
            >
              Deactivate
            </button>
          </div>
        </section>
      )}
    </div>
  )
}
