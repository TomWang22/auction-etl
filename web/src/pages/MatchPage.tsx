import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef, ICellRendererParams } from 'ag-grid-community'
import { Link } from 'react-router-dom'
import DataGrid from '../components/DataGrid'
import Tabs from '../components/Tabs'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { userLabel, useAuthUser } from '../lib/auth'
import { extractRows, formatCell } from '../lib/rows'

const MATCH_TABS = [
  { id: 'queue', label: 'Assignment Queue' },
  { id: 'alerts', label: 'Completeness Alerts' },
  { id: 'cohorts', label: 'Cohort Reporting' },
  { id: 'audit', label: 'Assignment Audit' },
] as const
type MatchTabId = (typeof MATCH_TABS)[number]['id']

type QueueRow = Row & {
  marketplace?: string
  listing_id?: string
  display_title?: string
  catalog_hint?: string
  auction_payload?: unknown
}

type PressingRow = Row & {
  pressing_id?: number
  display_artist?: string
  display_title?: string
  catalog_number?: string
  media_type?: string
  required_reference_count?: number
}

function pressingLabel(row: PressingRow): string {
  const required = Number(row.required_reference_count || 0)
  const reference = required ? `${required} required` : 'no master reference'
  return (
    `#${row.pressing_id} · ${row.display_artist || '—'} · ${row.display_title || '—'} · ` +
    `${row.catalog_number || '—'} · ${row.media_type || '—'} · ${reference}`
  )
}

function hitThumb(hit: Row): string {
  return String(hit.thumb || hit.discogs_thumb_url || '')
}

function hitId(hit: Row): number | null {
  const raw = hit.id ?? hit.discogs_id ?? hit.release_id
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? n : null
}

export default function MatchPage() {
  const user = useAuthUser()
  const [tab, setTab] = useState<MatchTabId>('queue')
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [marketplace, setMarketplace] = useState('')
  const [marketplaces, setMarketplaces] = useState<string[]>([])
  const [rows, setRows] = useState<QueueRow[]>([])
  const [total, setTotal] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)

  const [alertRows, setAlertRows] = useState<Row[]>([])
  const [alertHistory, setAlertHistory] = useState<Row[]>([])
  const [alertStats, setAlertStats] = useState<Row>({})
  const [cohortRows, setCohortRows] = useState<Row[]>([])
  const [auditRows, setAuditRows] = useState<Row[]>([])
  const [sideError, setSideError] = useState<string | null>(null)
  const [sideLoading, setSideLoading] = useState(false)

  const [selected, setSelected] = useState<QueueRow | null>(null)
  const [detail, setDetail] = useState<QueueRow | null>(null)

  const [pressingQ, setPressingQ] = useState('')
  const [pressings, setPressings] = useState<PressingRow[]>([])
  const [pressingId, setPressingId] = useState<number | null>(null)
  const [basisOptions, setBasisOptions] = useState<string[]>([])
  const [matchBasis, setMatchBasis] = useState('')
  const [confidence, setConfidence] = useState(0.95)
  const [reviewer, setReviewer] = useState('')
  const [reason, setReason] = useState('')
  const [scopeConfirmed, setScopeConfirmed] = useState(false)
  const [preview, setPreview] = useState<Row | null>(null)
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)

  const [discogsQ, setDiscogsQ] = useState('')
  const [discogsHits, setDiscogsHits] = useState<Row[]>([])
  const [discogsBusy, setDiscogsBusy] = useState(false)
  const [discogsError, setDiscogsError] = useState<string | null>(null)

  useEffect(() => {
    if (user && !reviewer) setReviewer(userLabel(user) || user.email || '')
  }, [user, reviewer])

  useEffect(() => {
    if (tab !== 'queue') return
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson<Row>(`/api/match/queue${qs({ q: query, marketplace, limit: 200 })}`)
      .then((payload) => {
        if (cancelled) return
        setRows(extractRows(payload).rows as QueueRow[])
        setTotal(typeof payload.total === 'number' ? payload.total : null)
        if (Array.isArray(payload.marketplaces)) {
          setMarketplaces(payload.marketplaces.map(String))
        }
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [tab, query, marketplace, reloadKey])

  useEffect(() => {
    if (tab === 'queue') return
    let cancelled = false
    setSideLoading(true)
    setSideError(null)
    const url =
      tab === 'alerts'
        ? '/api/match/alerts?limit=500'
        : tab === 'cohorts'
          ? '/api/match/cohorts'
          : '/api/match/audit?limit=400'
    fetchJson<Row>(url)
      .then((payload) => {
        if (cancelled) return
        if (tab === 'alerts') {
          setAlertRows(extractRows(payload).rows)
          setAlertHistory(Array.isArray(payload.history) ? (payload.history as Row[]) : [])
          setAlertStats((payload.stats as Row) || {})
        } else if (tab === 'cohorts') {
          setCohortRows(extractRows(payload).rows)
        } else {
          setAuditRows(extractRows(payload).rows)
        }
      })
      .catch((e: Error) => !cancelled && setSideError(e.message))
      .finally(() => !cancelled && setSideLoading(false))
    return () => {
      cancelled = true
    }
  }, [tab, reloadKey])

  useEffect(() => {
    fetchJson<{ options?: string[] }>('/api/match/basis-options')
      .then((payload) => {
        const options = Array.isArray(payload.options) ? payload.options.map(String) : []
        setBasisOptions(options)
        if (options.length && !matchBasis) setMatchBasis(options[0])
      })
      .catch(() => setBasisOptions([]))
  }, [])

  useEffect(() => {
    let cancelled = false
    const handle = window.setTimeout(() => {
      fetchJson(`/api/match/pressings${qs({ q: pressingQ, limit: 250 })}`)
        .then((payload) => {
          if (cancelled) return
          setPressings(extractRows(payload).rows as PressingRow[])
        })
        .catch(() => {
          if (!cancelled) setPressings([])
        })
    }, 200)
    return () => {
      cancelled = true
      window.clearTimeout(handle)
    }
  }, [pressingQ])

  useEffect(() => {
    if (!selected?.marketplace || !selected?.listing_id) {
      setDetail(null)
      return
    }
    let cancelled = false
    fetchJson<QueueRow>(
      `/api/match/queue/${encodeURIComponent(String(selected.marketplace))}/${encodeURIComponent(String(selected.listing_id))}`,
    )
      .then((row) => {
        if (cancelled) return
        setDetail(row)
        const hint = String(row.catalog_hint || row.display_title || '').trim()
        if (hint && !pressingQ) setPressingQ(hint)
        if (hint && !discogsQ) setDiscogsQ(hint)
      })
      .catch((e: Error) => !cancelled && setError(e.message))
    return () => {
      cancelled = true
    }
  }, [selected?.marketplace, selected?.listing_id])

  const selectedPressing = useMemo(
    () => pressings.find((row) => Number(row.pressing_id) === pressingId) || null,
    [pressings, pressingId],
  )

  function submit(e: FormEvent) {
    e.preventDefault()
    setQuery(q.trim())
  }

  async function runPreview() {
    if (!selected?.marketplace || !selected?.listing_id || !pressingId) return
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      const result = await fetchJson<Row>('/api/match/preview', {
        method: 'POST',
        body: JSON.stringify({
          marketplace: selected.marketplace,
          listing_id: selected.listing_id,
          pressing_id: pressingId,
          match_basis: matchBasis,
          match_confidence: confidence,
          reviewer,
          reason,
          scope_confirmed: scopeConfirmed,
        }),
      })
      setPreview(result)
      setToken(String(result.confirmation_token || ''))
      setStatus('Preview ready — confirm the token, then apply.')
    } catch (e) {
      setPreview(null)
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function runApply() {
    if (!preview || !selected?.marketplace || !selected?.listing_id || !pressingId) return
    const mutation = (preview.mutation || {}) as Row
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      await fetchJson('/api/match/apply', {
        method: 'POST',
        body: JSON.stringify({
          marketplace: mutation.marketplace || selected.marketplace,
          listing_id: mutation.listing_id || selected.listing_id,
          pressing_id: Number(mutation.pressing_id || pressingId),
          match_basis: String(mutation.match_basis || matchBasis),
          match_confidence: Number(mutation.match_confidence ?? confidence),
          reviewer: String(mutation.reviewer || reviewer),
          reason: String(mutation.reason || reason),
          scope_confirmed: true,
          confirmation_token: token.trim(),
        }),
      })
      setStatus('Reviewed assignment completed.')
      setPreview(null)
      setToken('')
      setSelected(null)
      setDetail(null)
      setPressingId(null)
      setReloadKey((n) => n + 1)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function searchDiscogs(e: FormEvent) {
    e.preventDefault()
    if (discogsQ.trim().length < 2) return
    setDiscogsBusy(true)
    setDiscogsError(null)
    try {
      const title = String(selected?.display_title || '')
      const payload = await fetchJson(
        '/api/match/discogs/search',
        {
          method: 'POST',
          body: JSON.stringify({
            query: discogsQ.trim(),
            title: title || undefined,
          }),
        },
      )
      setDiscogsHits(extractRows(payload).rows)
    } catch (err) {
      setDiscogsHits([])
      setDiscogsError((err as Error).message)
    } finally {
      setDiscogsBusy(false)
    }
  }

  function useDiscogsHit(hit: Row) {
    const catalog = String(hit.catno || hit.catalog_number || '').trim()
    const title = String(hit.title || '').trim()
    const needle = catalog || title
    if (needle) {
      setPressingQ(needle)
      setDiscogsQ(needle)
    }
  }

  const columns: ColDef[] = [
    { field: 'marketplace', headerName: 'Marketplace', width: 130 },
    { field: 'listing_id', headerName: 'Listing ID', width: 170 },
    {
      field: 'display_title',
      headerName: 'Title',
      flex: 1,
      minWidth: 280,
      tooltipValueGetter: (p) => formatCell(p.value),
    },
    { field: 'catalog_hint', headerName: 'Catalog hint', width: 140 },
    { field: 'queue_status', headerName: 'Status', width: 120 },
    {
      field: 'source_changed_at',
      headerName: 'Changed',
      width: 170,
      valueFormatter: (p) => formatCell(p.value),
    },
    {
      field: 'source_url',
      headerName: 'Link',
      width: 90,
      cellRenderer: (p: ICellRendererParams<Row>) => {
        const href = p.value
        if (!href || typeof href !== 'string') return null
        return (
          <a href={href} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
            Open
          </a>
        )
      },
    },
  ]

  const alertColumns: ColDef[] = useMemo(
    () => [
      { field: 'severity', headerName: 'Severity', width: 110 },
      { field: 'marketplace', headerName: 'Marketplace', width: 120 },
      { field: 'listing_id', headerName: 'Listing', width: 140 },
      { field: 'pressing_id', headerName: 'Pressing', width: 100 },
      {
        field: 'message',
        headerName: 'Message',
        flex: 1,
        minWidth: 240,
        tooltipValueGetter: (p) => formatCell(p.value),
      },
      {
        field: 'created_at',
        headerName: 'Created',
        width: 160,
        valueFormatter: (p) => formatCell(p.value),
      },
    ],
    [],
  )

  const cohortColumns: ColDef[] = useMemo(
    () => [
      { field: 'pressing_id', headerName: 'Pressing', width: 100 },
      { field: 'display_artist', headerName: 'Artist', width: 150 },
      { field: 'display_title', headerName: 'Title', flex: 1, minWidth: 200 },
      { field: 'catalog_number', headerName: 'Catalog', width: 120 },
      { field: 'media_type', headerName: 'Media', width: 100 },
      { field: 'status', headerName: 'Status', width: 120 },
      { field: 'listing_count', headerName: 'Listings', width: 100 },
      { field: 'missing_required_unit_count', headerName: 'Missing', width: 100 },
      { field: 'unknown_observation_count', headerName: 'Unknown', width: 100 },
    ],
    [],
  )

  const auditColumns: ColDef[] = useMemo(
    () => [
      {
        field: 'occurred_at',
        headerName: 'When',
        width: 170,
        valueFormatter: (p) => formatCell(p.value),
      },
      { field: 'action', headerName: 'Action', width: 120 },
      { field: 'marketplace', headerName: 'Marketplace', width: 120 },
      { field: 'listing_id', headerName: 'Listing', width: 140 },
      { field: 'pressing_id', headerName: 'Pressing', width: 100 },
      { field: 'actor', headerName: 'Actor', width: 140 },
      {
        field: 'reason',
        headerName: 'Reason',
        flex: 1,
        minWidth: 200,
        tooltipValueGetter: (p) => formatCell(p.value),
      },
    ],
    [],
  )

  return (
    <div className="page match-page">
      <header className="page-head">
        <h1>Match new listings</h1>
        <p className="muted">
          Select a queue listing, find the exact warehouse pressing (Discogs lookup helps locate the
          catalog), preview the assignment token, then apply — same contract as Streamlit.
        </p>
      </header>

      <Tabs tabs={[...MATCH_TABS]} active={tab} onChange={setTab} />

      {tab === 'queue' && (
        <form className="toolbar" onSubmit={submit}>
          <input
            type="search"
            placeholder="Search title, catalog, or listing id"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            style={{ width: 300 }}
          />
          <select value={marketplace} onChange={(e) => setMarketplace(e.target.value)}>
            <option value="">All marketplaces</option>
            {marketplaces.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
          <button className="btn" type="submit">
            Search
          </button>
          <div className="spacer" />
          <span className="muted small">
            {loading
              ? 'Loading…'
              : `${rows.length} shown${total != null ? ` · ${total} in queue` : ''}`}
          </span>
        </form>
      )}

      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      {sideError && <p className="error">{sideError}</p>}

      {tab === 'alerts' && (
        <section className="stack" style={{ gap: '0.75rem' }}>
          <div className="stat-row">
            <div className="stat-chip">
              <span className="muted small">Current alerts</span>
              <strong>{formatCell(alertStats.current)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Critical</span>
              <strong>{formatCell(alertStats.critical)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Warnings</span>
              <strong>{formatCell(alertStats.warning)}</strong>
            </div>
          </div>
          {sideLoading ? (
            <p className="muted">Loading alerts…</p>
          ) : (
            <>
              <h3>Current alerts</h3>
              <DataGrid rows={alertRows} columns={alertColumns} height={320} />
              <h3>Immutable alert history</h3>
              <DataGrid rows={alertHistory} columns={alertColumns} height={280} />
            </>
          )}
        </section>
      )}

      {tab === 'cohorts' && (
        <section>
          <p className="muted small">
            Cohort totals use the latest immutable snapshot for each listing and remain grouped by
            exact pressing and media type.
          </p>
          {sideLoading ? (
            <p className="muted">Loading cohorts…</p>
          ) : (
            <DataGrid rows={cohortRows} columns={cohortColumns} height={520} />
          )}
        </section>
      )}

      {tab === 'audit' && (
        <section>
          <p className="muted small">
            Assignment audit history is immutable. Migration baseline events and every reviewed write
            remain chronologically visible.
          </p>
          {sideLoading ? (
            <p className="muted">Loading audit…</p>
          ) : (
            <DataGrid rows={auditRows} columns={auditColumns} height={520} />
          )}
        </section>
      )}

      {tab === 'queue' && (
      <div className="match-layout">
        <div className="match-queue">
          <DataGrid
            rows={rows}
            columns={columns}
            height="calc(100vh - 280px)"
            onRowClick={(row) => {
              setSelected(row as QueueRow)
              setPreview(null)
              setToken('')
              setStatus(null)
              setDiscogsHits([])
            }}
          />
        </div>

        <aside className="match-editor">
          {!selected ? (
            <p className="muted">Select a listing in the queue to assign an exact pressing.</p>
          ) : (
            <>
              <div className="match-editor-head">
                <h2>
                  {selected.marketplace} · {selected.listing_id}
                </h2>
                <p className="muted small">{String(selected.display_title || '')}</p>
                <button
                  className="btn"
                  type="button"
                  onClick={() => {
                    setSelected(null)
                    setDetail(null)
                    setPreview(null)
                  }}
                >
                  Clear selection
                </button>
              </div>

              {detail?.auction_payload != null && (
                <details className="match-payload">
                  <summary>Auction payload</summary>
                  <pre>{JSON.stringify(detail.auction_payload, null, 2)}</pre>
                </details>
              )}

              <section className="match-section">
                <h3>Look up on Discogs</h3>
                <p className="muted small">
                  Same Discogs search as Review. Pick a cover to seed the pressing search by catalog.
                </p>
                <form className="toolbar" onSubmit={searchDiscogs}>
                  <input
                    type="search"
                    value={discogsQ}
                    onChange={(e) => setDiscogsQ(e.target.value)}
                    placeholder="1972, catalog, or album"
                  />
                  <button className="btn" type="submit" disabled={discogsBusy}>
                    {discogsBusy ? 'Looking up…' : 'Look up'}
                  </button>
                </form>
                {discogsError && <p className="error">{discogsError}</p>}
                {discogsHits.length > 0 && (
                  <div className="discogs-hits">
                    {discogsHits.slice(0, 12).map((hit) => {
                      const id = hitId(hit)
                      const thumb = hitThumb(hit)
                      return (
                        <button
                          key={String(id || hit.title)}
                          type="button"
                          className="discogs-hit"
                          onClick={() => useDiscogsHit(hit)}
                        >
                          {thumb ? <img src={thumb} alt="" /> : <span className="discogs-hit-blank" />}
                          <span>
                            <strong>{String(hit.title || 'Release')}</strong>
                            <span className="muted small">
                              {String(hit.catno || hit.catalog_number || '—')} ·{' '}
                              {String(hit.year || '—')}
                            </span>
                          </span>
                        </button>
                      )
                    })}
                  </div>
                )}
              </section>

              <section className="match-section">
                <h3>Reviewed exact pressing</h3>
                <label className="field">
                  <span>Search pressings</span>
                  <input
                    type="search"
                    value={pressingQ}
                    onChange={(e) => setPressingQ(e.target.value)}
                    placeholder="Artist, title, catalog, pressing id"
                  />
                </label>
                <label className="field">
                  <span>Pressing</span>
                  <select
                    value={pressingId ?? ''}
                    onChange={(e) =>
                      setPressingId(e.target.value ? Number(e.target.value) : null)
                    }
                  >
                    <option value="">Select a pressing…</option>
                    {pressings.map((row) => (
                      <option key={String(row.pressing_id)} value={Number(row.pressing_id)}>
                        {pressingLabel(row)}
                      </option>
                    ))}
                  </select>
                </label>
                {selectedPressing && Number(selectedPressing.required_reference_count || 0) === 0 && (
                  <p className="warn-note">
                    This pressing has no REQUIRED master-reference rows. Assignment can proceed, but
                    Listing Completeness will stay at NO_VERIFIED_REFERENCE until Completeness
                    Reference asserts components.{' '}
                    <Link
                      to={`/pressing-contents?pressing_id=${Number(selectedPressing.pressing_id)}`}
                    >
                      Open Completeness Reference
                    </Link>
                  </p>
                )}
              </section>

              <section className="match-section">
                <h3>Assignment</h3>
                <label className="field">
                  <span>Match basis</span>
                  <select value={matchBasis} onChange={(e) => setMatchBasis(e.target.value)}>
                    {basisOptions.map((option) => (
                      <option key={option} value={option}>
                        {option}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Match confidence</span>
                  <input
                    type="number"
                    min={0}
                    max={1}
                    step={0.01}
                    value={confidence}
                    onChange={(e) => setConfidence(Number(e.target.value))}
                  />
                </label>
                <label className="field">
                  <span>Reviewer</span>
                  <input value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
                </label>
                <label className="field">
                  <span>Reviewed assignment reason</span>
                  <textarea
                    rows={3}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="At least 12 characters"
                  />
                </label>
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={scopeConfirmed}
                    onChange={(e) => setScopeConfirmed(e.target.checked)}
                  />
                  <span>
                    I confirm this assignment identifies the exact pressing only; it does not infer
                    component completeness, condition, or physical-copy lineage.
                  </span>
                </label>
                <div className="toolbar">
                  <button
                    className="btn"
                    type="button"
                    disabled={busy || !pressingId || !scopeConfirmed || reason.trim().length < 12}
                    onClick={() => void runPreview()}
                  >
                    Preview reviewed assignment
                  </button>
                </div>
              </section>

              {preview && (
                <section className="match-section">
                  <h3>Deterministic assignment preview</h3>
                  <p className="muted small">
                    Token: <code>{String(preview.confirmation_token || '')}</code>
                  </p>
                  <details>
                    <summary>Preview JSON</summary>
                    <pre>{JSON.stringify(preview, null, 2)}</pre>
                  </details>
                  <label className="field">
                    <span>Confirmation token</span>
                    <input value={token} onChange={(e) => setToken(e.target.value)} />
                  </label>
                  <button
                    className="btn primary"
                    type="button"
                    disabled={busy || !token.trim()}
                    onClick={() => void runApply()}
                  >
                    Apply reviewed assignment
                  </button>
                </section>
              )}
            </>
          )}
        </aside>
      </div>
      )}
    </div>
  )
}
