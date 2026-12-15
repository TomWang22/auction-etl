import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef, ICellRendererParams } from 'ag-grid-community'
import { Link } from 'react-router-dom'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const MARKETPLACES = ['ebay', 'gripsweat', 'yahoo_auction', 'yahoo_fleamarket'] as const

const STATUS_SOURCES = ['ebay', 'buyee', 'gripsweat'] as const
type StatusSource = (typeof STATUS_SOURCES)[number]

const SOURCE_LABELS: Record<StatusSource, string> = {
  ebay: 'eBay',
  buyee: 'Buyee',
  gripsweat: 'Gripsweat',
}

const SOURCE_ICONS: Record<string, string> = {
  waiting: '⚪',
  running: '🔵',
  observed: '🟡',
  unavailable: '⚠️',
  awaiting_handoff: '📦',
  authentication_required: '🔐',
  done: '✅',
  skipped: '⏭️',
  rate_limited: '🟠',
  failed: '❌',
  not_run: '⚪',
  interrupted: '⏹️',
  not_refreshed: '⚪',
  unknown: '❔',
}

const RUNNING_STATES = new Set(['queued', 'running'])

type RefreshStatus = {
  status?: string
  state?: string
  phase?: string
  message?: string
  error?: string | null
  marketplace_states?: Record<string, string>
  source_states?: Record<string, string>
  finished_at?: string
  job_id?: string
  id?: string
}

function sourceStates(status: RefreshStatus | null): Record<StatusSource, string> {
  const result = Object.fromEntries(STATUS_SOURCES.map((s) => [s, 'not_refreshed'])) as Record<
    StatusSource,
    string
  >
  if (!status) return result
  const raw = status.source_states || status.marketplace_states || {}
  for (const source of STATUS_SOURCES) {
    const value = raw[source]
    if (value != null && String(value).trim()) {
      result[source] = String(value).toLowerCase()
    }
  }
  return result
}

function refreshBanner(status: RefreshStatus | null): { tone: string; text: string } | null {
  if (!status) return null
  const state = String(status.status || status.state || '').toLowerCase()
  const states = sourceStates(status)
  const jobId = String(status.job_id || status.id || '').slice(0, 8)
  if (RUNNING_STATES.has(state)) {
    return {
      tone: 'info',
      text: `Production marketplace refresh in progress${status.phase ? ` · ${status.phase}` : ''}${
        jobId ? ` · job ${jobId}` : ''
      }.`,
    }
  }
  if (state === 'completed') {
    const incomplete = STATUS_SOURCES.filter(
      (key) => !['done', 'skipped', 'rate_limited'].includes(states[key]),
    ).map((key) => SOURCE_LABELS[key])
    if (incomplete.length === 0) {
      return { tone: 'ok', text: 'Tracked-artist marketplace refresh completed.' }
    }
    return {
      tone: 'warn',
      text: `Refresh finished with incomplete sources: ${incomplete.join(', ')}.`,
    }
  }
  if (state === 'failed') {
    return {
      tone: 'error',
      text: status.error || status.message || status.phase || 'Marketplace refresh failed.',
    }
  }
  return null
}

export default function ArtistsPage() {
  const [rows, setRows] = useState<Row[]>([])
  const [labels, setLabels] = useState<Record<string, string>>({})
  const [name, setName] = useState('')
  const [markets, setMarkets] = useState<string[]>([...MARKETPLACES])
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [refreshStatus, setRefreshStatus] = useState<RefreshStatus | null>(null)
  const [refreshBusy, setRefreshBusy] = useState(false)

  async function loadArtists() {
    setLoading(true)
    setError(null)
    try {
      const payload = await fetchJson<Row>('/api/artists')
      setRows(extractRows(payload).rows)
      const map = payload.marketplace_labels
      if (map && typeof map === 'object') setLabels(map as Record<string, string>)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  async function loadRefresh() {
    try {
      const payload = await fetchJson<{ status?: RefreshStatus | null }>(
        '/api/refresh/jobs?limit=1',
      )
      setRefreshStatus(payload.status ?? null)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  useEffect(() => {
    void loadArtists()
    void loadRefresh()
  }, [])

  const overallState = String(refreshStatus?.status || refreshStatus?.state || '').toLowerCase()
  const isLive = RUNNING_STATES.has(overallState)

  useEffect(() => {
    const ms = isLive ? 2500 : 15000
    const id = window.setInterval(() => {
      void loadRefresh()
    }, ms)
    return () => window.clearInterval(id)
  }, [isLive])

  async function addArtist(e: FormEvent) {
    e.preventDefault()
    if (!name.trim()) return
    setStatus(null)
    setError(null)
    try {
      await fetchJson('/api/artists', {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), marketplaces: markets }),
      })
      setName('')
      setStatus('Artist saved')
      await loadArtists()
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function toggleEnabled(artistId: string, enabled: boolean) {
    setError(null)
    try {
      await fetchJson(`/api/artists/${encodeURIComponent(artistId)}/enabled`, {
        method: 'PATCH',
        body: JSON.stringify({ enabled }),
      })
      await loadArtists()
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function remove(artistId: string) {
    if (!window.confirm('Remove this tracked artist?')) return
    setError(null)
    try {
      await fetchJson(`/api/artists/${encodeURIComponent(artistId)}`, { method: 'DELETE' })
      await loadArtists()
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function startRefresh() {
    setRefreshBusy(true)
    setStatus(null)
    setError(null)
    try {
      const result = await fetchJson<{ created?: boolean }>('/api/refresh/jobs', {
        method: 'POST',
      })
      setStatus(
        result.created
          ? 'Production marketplace refresh started.'
          : 'Reusing existing queued/running refresh job.',
      )
      await loadRefresh()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setRefreshBusy(false)
    }
  }

  const metrics = useMemo(() => {
    const active = rows.filter((row) => Boolean(row.enabled))
    let marketplaceSearches = 0
    for (const row of active) {
      const enabledMarkets = Array.isArray(row.marketplaces) ? row.marketplaces : []
      marketplaceSearches += enabledMarkets.length
    }
    return {
      artists: rows.length,
      active: active.length,
      marketplaceSearches,
    }
  }, [rows])

  const states = useMemo(() => sourceStates(refreshStatus), [refreshStatus])
  const banner = useMemo(() => refreshBanner(refreshStatus), [refreshStatus])
  const canRefresh = metrics.marketplaceSearches > 0

  const columns: ColDef[] = [
    { field: 'name', headerName: 'Artist', width: 200 },
    {
      field: 'enabled',
      headerName: 'Enabled',
      width: 110,
      cellRenderer: (p: ICellRendererParams<Row>) => (
        <input
          type="checkbox"
          checked={Boolean(p.value)}
          onChange={(e) => p.data?.id && void toggleEnabled(String(p.data.id), e.target.checked)}
        />
      ),
    },
    {
      field: 'marketplace_labels',
      headerName: 'Marketplaces',
      width: 280,
      valueFormatter: (p) => (Array.isArray(p.value) ? p.value.join(', ') : formatCell(p.value)),
    },
    {
      field: 'ebay_coverage',
      headerName: 'eBay',
      width: 120,
      valueGetter: (p) => {
        const enabled = Array.isArray(p.data?.marketplaces)
          ? (p.data?.marketplaces as string[]).includes('ebay')
          : false
        if (!enabled || !p.data?.enabled) return '—'
        return states.ebay
      },
      valueFormatter: (p) => {
        const value = String(p.value || '')
        if (!value || value === '—') return '—'
        return `${SOURCE_ICONS[value] || SOURCE_ICONS.unknown} ${value.replace(/_/g, ' ')}`
      },
    },
    {
      field: 'gripsweat_coverage',
      headerName: 'Gripsweat',
      width: 130,
      valueGetter: (p) => {
        const enabled = Array.isArray(p.data?.marketplaces)
          ? (p.data?.marketplaces as string[]).includes('gripsweat')
          : false
        if (!enabled || !p.data?.enabled) return '—'
        return states.gripsweat
      },
      valueFormatter: (p) => {
        const value = String(p.value || '')
        if (!value || value === '—') return '—'
        return `${SOURCE_ICONS[value] || SOURCE_ICONS.unknown} ${value.replace(/_/g, ' ')}`
      },
    },
    {
      field: 'search_links',
      headerName: 'Search',
      flex: 1,
      minWidth: 280,
      cellRenderer: (p: ICellRendererParams<Row>) => {
        const links = p.value
        if (!links || typeof links !== 'object') return null
        return (
          <span className="link-row">
            {Object.entries(links as Record<string, string>).map(([key, href]) => (
              <a key={key} href={href} target="_blank" rel="noreferrer">
                {labels[key] || key} ↗
              </a>
            ))}
          </span>
        )
      },
    },
    {
      field: 'id',
      headerName: '',
      width: 100,
      cellRenderer: (p: ICellRendererParams<Row>) => (
        <button className="btn" type="button" onClick={() => p.value && void remove(String(p.value))}>
          Remove
        </button>
      ),
    },
  ]

  return (
    <div className="page">
      <header className="page-head">
        <h1>Artists to track</h1>
        <p className="muted">
          Artists marketplace refreshes search for. Enable platforms and open live search links.
        </p>
      </header>

      <div className="stat-row">
        <div className="stat-chip">
          <span className="muted small">Artists</span>
          <strong>{metrics.artists.toLocaleString()}</strong>
        </div>
        <div className="stat-chip">
          <span className="muted small">Active</span>
          <strong>{metrics.active.toLocaleString()}</strong>
        </div>
        <div className="stat-chip">
          <span className="muted small">Marketplace searches</span>
          <strong>{metrics.marketplaceSearches.toLocaleString()}</strong>
        </div>
      </div>

      <section className="refresh-status">
        <div className="refresh-status-head">
          <h2>Refresh tracked artists</h2>
          <p className="muted small">
            Same production marketplace refresh as{' '}
            <Link to="/refresh">Refresh marketplace sales</Link>.
          </p>
        </div>
        <div className="toolbar">
          <button
            type="button"
            className="btn primary"
            disabled={refreshBusy || isLive || !canRefresh}
            onClick={() => void startRefresh()}
          >
            {refreshBusy || isLive ? 'Refreshing…' : 'Refresh tracked artists'}
          </button>
          {!canRefresh && (
            <span className="muted small">
              Enable at least one artist marketplace before refreshing.
            </span>
          )}
          {!refreshStatus && canRefresh && (
            <span className="muted small">No production marketplace refresh has been recorded yet.</span>
          )}
        </div>
        <div className="stat-row">
          {STATUS_SOURCES.map((source) => {
            const state = states[source]
            return (
              <div key={source} className="stat-chip">
                <span className="muted small">{SOURCE_LABELS[source]}</span>
                <strong>
                  {SOURCE_ICONS[state] || SOURCE_ICONS.unknown} {state.replace(/_/g, ' ')}
                </strong>
              </div>
            )
          })}
        </div>
        {banner && <div className={`status-banner tone-${banner.tone}`}>{banner.text}</div>}
        <p className="muted small">
          eBay / Gripsweat columns reflect the latest durable refresh job state for enabled targets.
        </p>
      </section>

      <form className="toolbar" onSubmit={addArtist}>
        <input
          type="text"
          placeholder="Artist name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          style={{ width: 240 }}
        />
        <div className="chip-row">
          {MARKETPLACES.map((key) => (
            <label key={key} className="chip">
              <input
                type="checkbox"
                checked={markets.includes(key)}
                onChange={(e) =>
                  setMarkets((prev) =>
                    e.target.checked ? [...prev, key] : prev.filter((m) => m !== key),
                  )
                }
              />
              {labels[key] || key}
            </label>
          ))}
        </div>
        <button className="btn primary" type="submit">
          Add / update
        </button>
        <div className="spacer" />
        <span className="muted small">{loading ? 'Loading…' : `${rows.length} artist(s)`}</span>
      </form>

      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      <DataGrid rows={rows} columns={columns} height="calc(100vh - 420px)" />
    </div>
  )
}
