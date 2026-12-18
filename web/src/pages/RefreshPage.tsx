import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import type { ColDef, ICellRendererParams } from 'ag-grid-community'
import BarChart from '../components/BarChart'
import type { BarDatum } from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import ScrapingModalityLegend from '../components/ScrapingModalityLegend'
import StackedBarChart from '../components/StackedBarChart'
import { colorForSeries } from '../components/StackedBarChart'
import { downloadUrl, fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const PLANNED_SOURCES = [
  'ebay',
  'gripsweat',
  'yahoo_auction',
  'yahoo_fleamarket',
  'buyee',
] as const

type MarketplaceKey = (typeof PLANNED_SOURCES)[number]

const SOURCE_LABELS: Record<MarketplaceKey, string> = {
  ebay: 'eBay',
  gripsweat: 'Gripsweat',
  yahoo_auction: 'Yahoo Auctions',
  yahoo_fleamarket: 'Yahoo フリマ',
  buyee: 'Buyee',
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
  unknown: '❔',
}

const RUNNING_STATES = new Set(['queued', 'running'])

type MarketplaceDetails = {
  newly_ingested?: number
  detail_scraped?: number
  message?: string
  error?: string
}

type RefreshStatus = {
  status?: string
  state?: string
  phase?: string
  message?: string
  error?: string | null
  marketplace_states?: Record<string, string>
  source_states?: Record<string, string>
  summary?: { marketplaces?: Record<string, MarketplaceDetails> }
  identity_fill?: { caption?: string }
  started_at?: string
  finished_at?: string
}

function sourceStates(status: RefreshStatus | null): Record<MarketplaceKey, string> {
  const result = Object.fromEntries(PLANNED_SOURCES.map((s) => [s, 'waiting'])) as Record<
    MarketplaceKey,
    string
  >
  if (!status) return result
  const raw = status.source_states || status.marketplace_states || {}
  for (const source of PLANNED_SOURCES) {
    const value = raw[source]
    if (value != null && String(value).trim()) {
      result[source] = String(value).toLowerCase()
    }
  }
  return result
}

function marketplaceSummary(status: RefreshStatus | null): Record<string, MarketplaceDetails> {
  const raw = status?.summary?.marketplaces
  if (!raw || typeof raw !== 'object') return {}
  return raw
}

function sourceRecordCounts(
  details: MarketplaceDetails,
  state: string,
): { processed: number; newRecords: number } {
  const newRecords = Math.max(0, Number(details.newly_ingested || 0))
  const detailScraped = Math.max(0, Number(details.detail_scraped || 0))
  const processed = state === 'done' ? newRecords : Math.min(detailScraped, newRecords)
  return { processed, newRecords }
}

function ingestionRecordCounts(status: RefreshStatus | null): {
  processed: number
  newRecords: number
} {
  const states = sourceStates(status)
  const summary = marketplaceSummary(status)
  let processed = 0
  let newRecords = 0
  for (const source of PLANNED_SOURCES) {
    const counts = sourceRecordCounts(summary[source] || {}, states[source])
    processed += counts.processed
    newRecords += counts.newRecords
  }
  return { processed, newRecords }
}

function stageCounts(status: RefreshStatus | null) {
  const states = sourceStates(status)
  let completed = 0
  let failed = 0
  let unavailable = 0
  let rateLimited = 0
  let notRun = 0
  let interrupted = 0
  for (const source of PLANNED_SOURCES) {
    const state = states[source]
    if (state === 'done' || state === 'skipped') completed += 1
    else if (state === 'failed') failed += 1
    else if (state === 'unavailable') unavailable += 1
    else if (state === 'rate_limited') rateLimited += 1
    else if (state === 'not_run') notRun += 1
    else if (state === 'interrupted') interrupted += 1
  }
  return {
    completed,
    failed,
    unavailable,
    rateLimited,
    notRun,
    interrupted,
    total: PLANNED_SOURCES.length,
  }
}

function displayPhase(status: RefreshStatus | null): string {
  if (!status) return 'No refresh yet'
  const state = String(status.status || status.state || 'unknown').toLowerCase()
  const states = sourceStates(status)
  const allDone = PLANNED_SOURCES.every((s) =>
    ['done', 'skipped', 'rate_limited'].includes(states[s]),
  )
  if (state === 'completed') {
    if (allDone) return 'Completed'
    if (
      PLANNED_SOURCES.some((s) => states[s] === 'rate_limited') &&
      !PLANNED_SOURCES.some((s) =>
        ['failed', 'unavailable', 'authentication_required'].includes(states[s]),
      )
    ) {
      return 'Completed with rate limits'
    }
    return 'Completed with issues'
  }
  if (state === 'failed') return 'Failed'
  if (RUNNING_STATES.has(state)) return status.phase || 'In progress'
  if (state === 'cancelled') return 'Cancelled'
  return status.phase || 'Status unavailable'
}

function cardCaptions(opts: {
  state: string
  processed: number
  newRecords: number
  reason: string
}): string[] {
  const lines: string[] = []
  if (opts.newRecords > 0) {
    lines.push(`Processed ${opts.processed.toLocaleString()} of ${opts.newRecords.toLocaleString()}`)
  } else if (opts.state === 'running') {
    lines.push('Looking for new sales…')
  }
  const failureStates = new Set([
    'failed',
    'unavailable',
    'interrupted',
    'awaiting_handoff',
    'authentication_required',
  ])
  if (failureStates.has(opts.state)) {
    const cleaned = opts.reason.trim()
    if (cleaned) lines.push(cleaned)
    else if (opts.state === 'authentication_required') {
      lines.push('Sign in in the opened browser window, then retry.')
    } else if (opts.state === 'unavailable') {
      lines.push('Signed-in session could not be used this run.')
    }
  }
  return lines
}

function statusBanner(status: RefreshStatus | null): { tone: string; text: string } | null {
  if (!status) return null
  const state = String(status.status || status.state || '').toLowerCase()
  const states = sourceStates(status)
  const pick = (key: string) =>
    PLANNED_SOURCES.filter((s) => states[s] === key).map((s) => SOURCE_LABELS[s])

  if (RUNNING_STATES.has(state)) {
    return {
      tone: 'info',
      text: 'Marketplace data is refreshing in the background. You can leave this page and come back later.',
    }
  }
  if (state === 'completed') {
    const unavailable = pick('unavailable')
    const auth = pick('authentication_required')
    const failed = pick('failed')
    const rateLimited = pick('rate_limited')
    if (
      PLANNED_SOURCES.every((s) =>
        ['done', 'skipped', 'rate_limited'].includes(states[s]),
      ) &&
      !unavailable.length &&
      !auth.length &&
      !failed.length
    ) {
      return { tone: 'ok', text: 'Marketplace sales are up to date.' }
    }
    if (unavailable.length) {
      return {
        tone: 'warn',
        text: `Refresh finished, but ${unavailable.join(', ')} was unavailable. Only completed marketplaces are up to date.`,
      }
    }
    if (auth.length) {
      return {
        tone: 'warn',
        text: `Refresh finished, but ${auth.join(', ')} needs a signed-in session. Start refresh again and complete sign-in when prompted.`,
      }
    }
    if (failed.length) {
      return {
        tone: 'error',
        text: `The refresh finished with marketplace failures: ${failed.join(', ')}.`,
      }
    }
    if (rateLimited.length) {
      return {
        tone: 'warn',
        text: `Refresh finished with rate limits on ${rateLimited.join(', ')}.`,
      }
    }
    return { tone: 'warn', text: 'Refresh finished, but not every marketplace completed cleanly.' }
  }
  if (state === 'failed') {
    return {
      tone: 'error',
      text: status.message || status.error || 'The marketplace refresh did not finish.',
    }
  }
  return null
}

type ActivityPayload = {
  windows?: string[]
  window?: string
  this_week?: number
  previous_week?: number
  chart_columns?: string[]
  chart?: Array<Record<string, string | number>>
  by_marketplace?: Array<{ marketplace: string; count: number }>
  rows?: Row[]
  total?: number
  caption?: string
}

export default function RefreshPage() {
  const [rows, setRows] = useState<Row[]>([])
  const [refreshStatus, setRefreshStatus] = useState<RefreshStatus | null>(null)
  const [activity, setActivity] = useState<ActivityPayload | null>(null)
  const [activityWindow, setActivityWindow] = useState('This run')
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)

  async function loadActivity(windowName: string) {
    try {
      const payload = await fetchJson<ActivityPayload>(
        `/api/refresh/activity?window=${encodeURIComponent(windowName)}`,
      )
      setActivity(payload)
      if (payload.window) setActivityWindow(payload.window)
    } catch {
      /* activity is secondary; jobs load owns the error banner */
    }
  }

  async function load() {
    setLoading(true)
    setError(null)
    try {
      const payload = await fetchJson<{
        rows?: Row[]
        status?: RefreshStatus | null
      }>('/api/refresh/jobs?limit=50')
      setRows(extractRows(payload).rows)
      setRefreshStatus(payload.status ?? null)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  const overallState = String(refreshStatus?.status || refreshStatus?.state || '').toLowerCase()
  const isLive = RUNNING_STATES.has(overallState)

  useEffect(() => {
    void load()
    void loadActivity(activityWindow)
  }, [])

  useEffect(() => {
    const ms = isLive ? 2500 : 15000
    const id = window.setInterval(() => {
      void load()
      void loadActivity(activityWindow)
    }, ms)
    return () => window.clearInterval(id)
  }, [isLive, activityWindow])

  useEffect(() => {
    void loadActivity(activityWindow)
  }, [activityWindow])

  // Drop the transient "queued" line once the job finishes so the page
  // reads as done (banner already says Marketplace sales are up to date).
  useEffect(() => {
    if (!status) return
    if (!['completed', 'failed', 'cancelled'].includes(overallState)) return
    if (
      status === 'Refresh job queued' ||
      status === 'Reusing existing queued/running job' ||
      status === 'Cancellation requested'
    ) {
      setStatus(null)
    }
  }, [overallState, status])

  async function startJob() {
    setBusy(true)
    setStatus(null)
    setError(null)
    try {
      const result = await fetchJson<{ created?: boolean }>('/api/refresh/jobs', {
        method: 'POST',
      })
      setStatus(result.created ? 'Refresh job queued' : 'Reusing existing queued/running job')
      await load()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  async function cancelJob(jobId: string) {
    setBusy(true)
    setError(null)
    try {
      await fetchJson(`/api/refresh/jobs/${encodeURIComponent(jobId)}/cancel`, {
        method: 'POST',
      })
      setStatus('Cancellation requested')
      await load()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const states = useMemo(() => sourceStates(refreshStatus), [refreshStatus])
  const summary = useMemo(() => marketplaceSummary(refreshStatus), [refreshStatus])
  const { processed, newRecords } = useMemo(
    () => ingestionRecordCounts(refreshStatus),
    [refreshStatus],
  )
  const stages = useMemo(() => stageCounts(refreshStatus), [refreshStatus])
  const phase = displayPhase(refreshStatus)
  const banner = statusBanner(refreshStatus)
  const identityCaption = String(refreshStatus?.identity_fill?.caption || '').trim()

  const updatedStages = stages.completed + stages.rateLimited
  const stageFraction = stages.total ? updatedStages / stages.total : 0
  const stageParts = [
    `Marketplaces updated: ${updatedStages} of ${stages.total} (${Math.round(stageFraction * 100)}%)`,
  ]
  if (stages.failed) stageParts.push(`${stages.failed} failed`)
  if (stages.unavailable) stageParts.push(`${stages.unavailable} unavailable`)
  if (stages.rateLimited) stageParts.push(`${stages.rateLimited} rate limited`)
  if (stages.notRun) stageParts.push(`${stages.notRun} not run`)
  if (stages.interrupted) stageParts.push(`${stages.interrupted} interrupted`)

  let recordFraction = 1
  let recordText = 'Record processing finished'
  if (newRecords > 0) {
    recordFraction = Math.min(1, processed / newRecords)
    if (overallState === 'failed') {
      recordText = `Records processed before stop: ${processed.toLocaleString()} of ${newRecords.toLocaleString()} new records`
    } else if (isLive) {
      recordText = `Record processing: ${processed.toLocaleString()} of ${newRecords.toLocaleString()} new records found so far`
    } else {
      recordText = `Record processing: ${processed.toLocaleString()} of ${newRecords.toLocaleString()} new records`
    }
  } else if (isLive) {
    recordFraction = 0
    recordText = 'Looking for new sales…'
  } else if (stages.unavailable) {
    recordText = 'Record processing finished with an unavailable marketplace'
  }
  const showRecordBar = newRecords > 0 || isLive

  const daySeries = useMemo(() => {
    const columns = activity?.chart_columns || []
    return columns.map((label, index) => ({
      key: label,
      label,
      color: colorForSeries(index, label),
    }))
  }, [activity])

  const dayPoints = useMemo(() => {
    const chart = activity?.chart || []
    const columns = activity?.chart_columns || []
    return chart.map((point) => {
      const values: Record<string, number> = {}
      for (const col of columns) values[col] = Number(point[col] || 0)
      return { label: String(point.Day || '').slice(5), values }
    })
  }, [activity])

  const platformBars: BarDatum[] = useMemo(() => {
    return (activity?.by_marketplace || []).map((row) => ({
      label: row.marketplace,
      value: Number(row.count || 0),
    }))
  }, [activity])

  const activityRows = activity?.rows || []
  const activityColumns: ColDef[] = [
    { field: 'marketplace', headerName: 'Marketplace', width: 140 },
    { field: 'listing_id', headerName: 'Listing', width: 140 },
    { field: 'title', headerName: 'Title', flex: 1, minWidth: 220 },
    { field: 'catalog_number', headerName: 'Catalog', width: 120 },
    { field: 'added', headerName: 'Added', width: 140 },
  ]

  const columns: ColDef[] = [
    { field: 'id', headerName: 'Job', width: 280, tooltipValueGetter: (p) => formatCell(p.value) },
    { field: 'state', headerName: 'State', width: 110 },
    { field: 'trigger', headerName: 'Trigger', width: 110 },
    {
      field: 'requested_at',
      headerName: 'Requested',
      width: 180,
      valueFormatter: (p) => formatCell(p.value),
    },
    {
      field: 'started_at',
      headerName: 'Started',
      width: 180,
      valueFormatter: (p) => formatCell(p.value),
    },
    {
      field: 'finished_at',
      headerName: 'Finished',
      width: 180,
      valueFormatter: (p) => formatCell(p.value),
    },
    {
      field: 'message',
      headerName: 'Message',
      flex: 1,
      minWidth: 200,
      tooltipValueGetter: (p) => formatCell(p.value),
    },
    {
      field: 'id',
      headerName: '',
      width: 180,
      colId: 'actions',
      cellRenderer: (p: ICellRendererParams<Row>) => {
        const id = String(p.value || '')
        if (!id) return null
        const state = String(p.data?.state || '')
        const canCancel = ['queued', 'running'].includes(state)
        return (
          <span style={{ display: 'inline-flex', gap: 4 }}>
            <button
              className="btn"
              type="button"
              onClick={() =>
                void downloadUrl(
                  `/api/refresh/jobs/${encodeURIComponent(id)}.json`,
                  `refresh-job-${id}.json`,
                  'application/json',
                ).catch((e: Error) => setStatus(e.message))
              }
            >
              Log
            </button>
            {canCancel ? (
              <button
                className="btn"
                type="button"
                disabled={busy}
                onClick={() => void cancelJob(id)}
              >
                Cancel
              </button>
            ) : null}
          </span>
        )
      },
    },
  ]

  return (
    <div className="page">
      <header className="page-head">
        <h1>🔄 Refresh marketplace sales</h1>
        <p className="muted">
          Bring in the latest available sales from Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat
          (Buyee is legacy). The refresh continues in the background. See{' '}
          <Link to="/artists">🎵 Artists to track</Link> for who gets searched.
        </p>
      </header>

      <div className="toolbar">
        <button className="btn primary" type="button" disabled={busy} onClick={() => void startJob()}>
          {busy ? 'Working…' : 'Start refresh'}
        </button>
        <button className="btn" type="button" disabled={loading} onClick={() => void load()}>
          Reload
        </button>
        <div className="spacer" />
        <span className="muted small">{loading ? 'Loading…' : `${rows.length} job(s)`}</span>
      </div>

      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}

      <section className="refresh-status">
        <div className="refresh-status-head">
          <h2>Marketplace refresh</h2>
          <p className="muted small">Latest refresh · {phase}</p>
        </div>

        <div className="progress-block">
          <div className="progress-track" aria-hidden>
            <div className="progress-fill" style={{ width: `${Math.round(stageFraction * 100)}%` }} />
          </div>
          <p className="muted small">{stageParts.join(' · ')}</p>
        </div>

        {showRecordBar && (
          <div className="progress-block">
            <div className="progress-track" aria-hidden>
              <div
                className="progress-fill"
                style={{ width: `${Math.round(recordFraction * 100)}%` }}
              />
            </div>
            <p className="muted small">{recordText}</p>
          </div>
        )}

        <div className="stat-row">
          <div className="stat-chip">
            <span className="muted small">New records found</span>
            <strong>{newRecords.toLocaleString()}</strong>
          </div>
          {newRecords > 0 && (
            <div className="stat-chip">
              <span className="muted small">Processed</span>
              <strong>
                {processed.toLocaleString()} / {newRecords.toLocaleString()}
              </strong>
            </div>
          )}
        </div>

        <div className="marketplace-cards">
          {PLANNED_SOURCES.map((source) => {
            const state = states[source]
            const details = summary[source] || {}
            const counts = sourceRecordCounts(details, state)
            const reason = String(details.message || details.error || '')
            const captions = cardCaptions({
              state,
              processed: counts.processed,
              newRecords: counts.newRecords,
              reason,
            })
            const stateLabel = state.replace(/_/g, ' ')
            return (
              <article key={source} className={`marketplace-card state-${state}`}>
                <h3>
                  <span aria-hidden>{SOURCE_ICONS[state] || '❔'}</span> {SOURCE_LABELS[source]}
                </h3>
                <p className="muted small" style={{ textTransform: 'capitalize', margin: '0 0 0.25rem' }}>
                  {stateLabel}
                </p>
                <p className="marketplace-new">
                  <strong>{counts.newRecords.toLocaleString()}</strong> new
                </p>
                {captions.map((line) => (
                  <p key={line} className="muted small">
                    {line}
                  </p>
                ))}
              </article>
            )
          })}
        </div>

        {identityCaption && <p className="muted small">{identityCaption}</p>}

        {banner && <div className={`status-banner tone-${banner.tone}`}>{banner.text}</div>}

        <ScrapingModalityLegend />
      </section>

      <section className="refresh-status">
        <div className="refresh-status-head">
          <h2>What came in</h2>
          <p className="muted small">
            Catalog additions by day and by marketplace — Yahoo Auctions, Yahoo フリマ, eBay, and
            Gripsweat (Buyee legacy only).
          </p>
        </div>
        <div className="stat-row">
          <div className="stat-chip">
            <span className="muted small">This week</span>
            <strong>{Number(activity?.this_week || 0).toLocaleString()}</strong>
          </div>
          <div className="stat-chip">
            <span className="muted small">Previous week</span>
            <strong>{Number(activity?.previous_week || 0).toLocaleString()}</strong>
          </div>
          <div className="stat-chip">
            <span className="muted small">In {activityWindow.toLowerCase()}</span>
            <strong>{Number(activity?.total || 0).toLocaleString()}</strong>
          </div>
        </div>
        <div className="refresh-chart-grid">
          <StackedBarChart
            title="Additions by day"
            subtitle="Stacked by marketplace (last 14 days)"
            series={daySeries}
            points={dayPoints}
            height={220}
          />
          <BarChart
            title={`Platforms · ${activityWindow}`}
            data={platformBars}
            horizontal
            height={220}
          />
        </div>
        <div className="pill-row" role="tablist" aria-label="Ingestion window">
          {(activity?.windows || ['This run', 'Today', 'This week', 'Last 14 days']).map((name) => (
            <button
              key={name}
              type="button"
              className={name === activityWindow ? 'pill active' : 'pill'}
              onClick={() => setActivityWindow(name)}
            >
              {name}
            </button>
          ))}
        </div>
        <div className="toolbar">
          <button
            type="button"
            className="btn"
            disabled={!activityRows.length}
            onClick={() =>
              void downloadUrl(
                `/api/refresh/activity.csv?window=${encodeURIComponent(activityWindow)}`,
                `refresh-additions-${activityWindow.replace(/\s+/g, '-').toLowerCase()}.csv`,
                'text/csv',
              ).catch((e: Error) => setStatus(e.message))
            }
          >
            Export additions CSV
          </button>
        </div>
        <p className="muted small">
          {activity?.caption || 'Pick a window to inspect recent catalog rows.'}
        </p>
        <DataGrid rows={activityRows} columns={activityColumns} height={320} />
      </section>

      <details className="refresh-jobs-details">
        <summary>Previous refresh jobs ({rows.length})</summary>
        <DataGrid rows={rows} columns={columns} height={360} />
      </details>
    </div>
  )
}
