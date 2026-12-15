import { useCallback, useEffect, useMemo, useState } from 'react'
import type { ColDef, ICellRendererParams } from 'ag-grid-community'
import BarChart from '../components/BarChart'
import type { BarDatum } from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import DataView from '../components/DataView'
import Tabs from '../components/Tabs'
import { useApi } from '../components/useApi'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const TABS = [
  { id: 'shelf', label: 'Shelf' },
  { id: 'acquisition', label: 'Acquisition' },
  { id: 'spend', label: 'Spend' },
] as const
type TabId = (typeof TABS)[number]['id']

const shelfColumns: ColDef[] = [
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'listing_id', headerName: 'Listing', width: 140 },
  { field: 'artist_name', headerName: 'Artist', width: 160 },
  { field: 'title', headerName: 'Title', width: 280, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'seller', headerName: 'Seller', width: 120 },
  { field: 'catalog_number', headerName: 'Catalog #', width: 130 },
  { field: 'media_type', headerName: 'Media', width: 100 },
  { field: 'release_year', headerName: 'Year', width: 80 },
  { field: 'pressing_id', headerName: 'Pressing', width: 100 },
  { field: 'paid_amount', headerName: 'Paid', width: 100 },
  { field: 'paid_currency', headerName: 'Cur', width: 70 },
]

const purchasedColumns: ColDef[] = [
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'listing_id', headerName: 'Listing', width: 140 },
  { field: 'manual_purchase_date', headerName: 'Purchase date', width: 130 },
  { field: 'manual_purchase_price', headerName: 'Price', width: 100 },
  { field: 'manual_purchase_currency', headerName: 'Cur', width: 70 },
  {
    field: 'manual_purchase_notes',
    headerName: 'Notes',
    flex: 1,
    minWidth: 180,
    tooltipValueGetter: (p) => formatCell(p.value),
  },
]

function pairsToBars(pairs: unknown): BarDatum[] {
  if (!Array.isArray(pairs)) return []
  return pairs
    .map((item) => {
      if (Array.isArray(item) && item.length >= 2) {
        return { label: String(item[0]), value: Number(item[1]) || 0 }
      }
      return null
    })
    .filter((item): item is BarDatum => item != null && item.value > 0)
}

export default function CollectionPage() {
  const [tab, setTab] = useState<TabId>('shelf')
  const [grain, setGrain] = useState<'week' | 'month' | 'year'>('year')
  const [acqKey, setAcqKey] = useState(0)
  const { data, error, loading } = useApi(
    tab === 'acquisition' ? `/api/collection/acquisition?_=${acqKey}` : `/api/collection/${tab}`,
  )
  const [stats, setStats] = useState<Row | null>(null)
  const [statsError, setStatsError] = useState<string | null>(null)
  const [paste, setPaste] = useState('')
  const [importBusy, setImportBusy] = useState(false)
  const [importNote, setImportNote] = useState<string | null>(null)
  const [classifyStats, setClassifyStats] = useState<Row>({})
  const [pickRows, setPickRows] = useState<Row[]>([])
  const [pickChoice, setPickChoice] = useState<Record<string, number>>({})
  const [forceBuyee, setForceBuyee] = useState(false)

  useEffect(() => {
    if (tab !== 'shelf' && tab !== 'acquisition') return
    let cancelled = false
    fetchJson<Row>(`/api/collection/stats${qs({ grain })}`)
      .then((payload) => {
        if (!cancelled) {
          setStats(payload)
          setStatsError(null)
        }
      })
      .catch((e: Error) => {
        if (!cancelled) {
          setStats(null)
          setStatsError(e.message)
        }
      })
    return () => {
      cancelled = true
    }
  }, [tab, grain])

  const shelfRows = useMemo(() => extractRows(data).rows, [data])
  const breakdown = (stats?.breakdown as Row) || {}
  const formatCounts = (stats?.format_counts as Row) || {}
  const yearSpan = (stats?.year_span as Row) || {}

  const acquisitionRows = useMemo(() => extractRows(data).rows, [data])
  const pendingRows = useMemo(
    () => acquisitionRows.filter((row) => String(row.queue || '') === 'pending'),
    [acquisitionRows],
  )
  const purchasedRows = useMemo(
    () => acquisitionRows.filter((row) => String(row.queue || '') === 'purchased'),
    [acquisitionRows],
  )
  const acqStats = ((data as Row | null)?.stats as Row) || {}

  const refreshAcquisition = useCallback(() => setAcqKey((value) => value + 1), [])

  async function runImport() {
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/paste', {
        method: 'POST',
        body: JSON.stringify({ text: paste }),
      })
      setImportNote(String(result.note || 'Queued.'))
      if (result.ok) {
        setPaste('')
        refreshAcquisition()
      }
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Import failed')
    } finally {
      setImportBusy(false)
    }
  }

  async function dismissPending(externalId: string) {
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>(
        `/api/collection/import/pending/${encodeURIComponent(externalId)}`,
        { method: 'DELETE' },
      )
      setImportNote(String(result.note || 'Dismissed.'))
      refreshAcquisition()
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Dismiss failed')
    } finally {
      setImportBusy(false)
    }
  }

  async function clearPending() {
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/pending', { method: 'DELETE' })
      setImportNote(String(result.note || 'Cleared.'))
      setClassifyStats({})
      refreshAcquisition()
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Clear failed')
    } finally {
      setImportBusy(false)
    }
  }

  async function classifyPending() {
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/classify')
      setClassifyStats((result.stats as Row) || {})
      const picks = Array.isArray(result.picks) ? (result.picks as Row[]) : []
      setPickRows(picks)
      const defaults: Record<string, number> = {}
      for (const row of picks) {
        const id = String(row.external_id || '')
        const pressings = Array.isArray(row.pressings) ? (row.pressings as Row[]) : []
        const first = Number(pressings[0]?.pressing_id || 0)
        if (id && first > 0) defaults[id] = first
      }
      setPickChoice(defaults)
      const stats = (result.stats as Row) || {}
      const bits = Object.entries(stats)
        .filter(([, n]) => Number(n) > 0)
        .map(([label, n]) => `${label} ${Number(n).toLocaleString()}`)
      setImportNote(bits.length ? `Classified: ${bits.join(' · ')}` : 'Nothing to classify.')
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Classify failed')
    } finally {
      setImportBusy(false)
    }
  }

  async function landReady() {
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/land-ready', { method: 'POST' })
      setImportNote(String(result.note || 'Done.'))
      setClassifyStats({})
      setPickRows([])
      refreshAcquisition()
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Land failed')
    } finally {
      setImportBusy(false)
    }
  }

  async function landPick(externalId: string) {
    const pressingId = Number(pickChoice[externalId] || 0)
    if (!pressingId) {
      setImportNote('Pick a pressing first.')
      return
    }
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/land-pick', {
        method: 'POST',
        body: JSON.stringify({ external_id: externalId, pressing_id: pressingId }),
      })
      setImportNote(String(result.note || 'Landed pick.'))
      setPickRows((rows) => rows.filter((row) => String(row.external_id || '') !== externalId))
      refreshAcquisition()
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Land pick failed')
    } finally {
      setImportBusy(false)
    }
  }

  async function headedSync(source: 'ebay' | 'buyee') {
    setImportBusy(true)
    setImportNote(
      source === 'ebay'
        ? 'Opening headed eBay purchase history…'
        : 'Opening headed Buyee packages…',
    )
    try {
      const result = await fetchJson<Row>(
        source === 'ebay'
          ? '/api/collection/import/headed/ebay'
          : '/api/collection/import/headed/buyee',
        {
          method: 'POST',
          body: source === 'buyee' ? JSON.stringify({ force: forceBuyee }) : undefined,
        },
      )
      setImportNote(String(result.note || 'Sync finished.'))
      refreshAcquisition()
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Headed sync failed')
    } finally {
      setImportBusy(false)
    }
  }

  const pendingColumns: ColDef[] = useMemo(
    () => [
      { field: 'source', headerName: 'Source', width: 110 },
      { field: 'external_id', headerName: 'Listing', width: 140 },
      {
        field: 'title',
        headerName: 'Title',
        flex: 1,
        minWidth: 220,
        tooltipValueGetter: (p) => formatCell(p.value),
      },
      { field: 'seller', headerName: 'Seller', width: 120 },
      { field: 'paid_amount', headerName: 'Paid', width: 90 },
      { field: 'paid_currency', headerName: 'Cur', width: 70 },
      { field: 'paid_on', headerName: 'Paid on', width: 110 },
      { field: 'catalog_number', headerName: 'Catalog', width: 110 },
      {
        field: 'external_id',
        headerName: '',
        width: 110,
        colId: 'dismiss',
        cellRenderer: (p: ICellRendererParams<Row>) => {
          const id = String(p.value || '')
          if (!id) return null
          return (
            <button
              type="button"
              className="btn"
              disabled={importBusy}
              onClick={() => void dismissPending(id)}
            >
              Dismiss
            </button>
          )
        },
      },
    ],
    [importBusy],
  )

  return (
    <div className="page">
      <header className="page-head">
        <h1>My collection</h1>
        <p className="muted">
          Shelf, Acquisition, and Spend — tallies stay scoped to your tracked artists.
        </p>
      </header>
      <Tabs tabs={[...TABS]} active={tab} onChange={setTab} />

      {(tab === 'shelf' || tab === 'acquisition') && (
        <section className="stats-panel">
          <div className="stat-row">
            <div className="stat-chip">
              <span className="muted small">Copies</span>
              <strong>{formatCell(stats?.total)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">LPs</span>
              <strong>{formatCell(formatCounts.lp)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">EPs</span>
              <strong>{formatCell(formatCounts.ep)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Other formats</span>
              <strong>{formatCell(formatCounts.other)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Year span</span>
              <strong>
                {yearSpan.min != null && yearSpan.max != null
                  ? `${yearSpan.min}–${yearSpan.max}`
                  : '—'}
              </strong>
            </div>
          </div>

          <div className="toolbar">
            <span className="muted small">When</span>
            {(['week', 'month', 'year'] as const).map((value) => (
              <button
                key={value}
                type="button"
                className={grain === value ? 'btn primary' : 'btn'}
                onClick={() => setGrain(value)}
              >
                {value[0].toUpperCase() + value.slice(1)}
              </button>
            ))}
            {statsError && <span className="error">{statsError}</span>}
          </div>

          {tab === 'shelf' && (
            <div className="chart-grid">
              <BarChart title="By artist" data={pairsToBars(breakdown.artists)} horizontal />
              <BarChart
                title="EPs, LPs, and packages"
                data={pairsToBars(breakdown.packages)}
                horizontal
              />
              <BarChart title="Decades" data={pairsToBars(breakdown.decades)} />
              <BarChart title={`Records by ${grain}`} data={pairsToBars(breakdown.periods)} />
              <BarChart title="Where they came from" data={pairsToBars(breakdown.shops)} />
              <BarChart title="Auction / fixed / OBO" data={pairsToBars(breakdown.types)} />
            </div>
          )}
        </section>
      )}

      {loading && <p className="muted">Loading…</p>}
      {error && <p className="error">{error}</p>}
      {tab === 'shelf' && !loading && !error && (
        <DataGrid rows={shelfRows} columns={shelfColumns} height={420} />
      )}

      {tab === 'acquisition' && !loading && !error && (
        <section className="stack" style={{ gap: '0.85rem' }}>
          <div className="stat-row">
            <div className="stat-chip">
              <span className="muted small">Pending confirm</span>
              <strong>{formatCell(acqStats.pending ?? pendingRows.length)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Purchased marks</span>
              <strong>{formatCell(acqStats.purchased_marks ?? purchasedRows.length)}</strong>
            </div>
          </div>

          <div className="chart-card">
            <h3>Bring in purchases</h3>
            <p className="muted small">
              Paste a Buyee/eBay/Record City page, or run headed sync (needs the owner Chrome
              profile, same as Streamlit). Land ready matches + pick a pressing for multi-catalog
              rows.
            </p>
            <div className="toolbar" style={{ marginBottom: '0.45rem' }}>
              <button
                type="button"
                className="btn"
                disabled={importBusy}
                onClick={() => void headedSync('ebay')}
              >
                Sync eBay (headed)
              </button>
              <button
                type="button"
                className="btn"
                disabled={importBusy}
                onClick={() => void headedSync('buyee')}
              >
                Sync Buyee (headed)
              </button>
              <label className="check-inline">
                <input
                  type="checkbox"
                  checked={forceBuyee}
                  onChange={(e) => setForceBuyee(e.target.checked)}
                />
                Force re-fetch Buyee packages
              </label>
            </div>
            <textarea
              value={paste}
              onChange={(e) => setPaste(e.target.value)}
              rows={8}
              placeholder="Paste purchase page HTML / text / CSV here…"
              aria-label="Purchase paste"
              style={{ width: '100%', fontFamily: 'ui-monospace, monospace', fontSize: '0.85rem' }}
            />
            <div className="toolbar" style={{ marginTop: '0.5rem' }}>
              <button
                type="button"
                className="btn primary"
                disabled={importBusy || !paste.trim()}
                onClick={() => void runImport()}
              >
                {importBusy ? 'Working…' : 'Parse into pending'}
              </button>
              <button
                type="button"
                className="btn"
                disabled={importBusy || pendingRows.length === 0}
                onClick={() => void classifyPending()}
              >
                Classify pending
              </button>
              <button
                type="button"
                className="btn"
                disabled={importBusy || pendingRows.length === 0}
                onClick={() => void landReady()}
              >
                Land ready matches
              </button>
              <button
                type="button"
                className="btn"
                disabled={importBusy || pendingRows.length === 0}
                onClick={() => void clearPending()}
              >
                Clear pending
              </button>
              {importNote && <span className="muted small">{importNote}</span>}
            </div>
            {Object.keys(classifyStats).length > 0 && (
              <p className="muted small" style={{ marginTop: '0.35rem' }}>
                Last classify:{' '}
                {Object.entries(classifyStats)
                  .map(([label, n]) => `${label} ${Number(n).toLocaleString()}`)
                  .join(' · ')}
              </p>
            )}
          </div>

          {pickRows.length > 0 && (
            <div className="chart-card">
              <h3>Need a pressing pick ({pickRows.length})</h3>
              <p className="muted small">
                More than one warehouse pressing shares this catalog. Choose one, then land it.
              </p>
              <div className="stack" style={{ gap: '0.55rem' }}>
                {pickRows.map((row) => {
                  const id = String(row.external_id || '')
                  const pressings = Array.isArray(row.pressings) ? (row.pressings as Row[]) : []
                  return (
                    <div key={id} className="toolbar" style={{ alignItems: 'center' }}>
                      <div style={{ flex: 1, minWidth: 220 }}>
                        <strong>{String(row.title || id)}</strong>
                        <div className="muted small">
                          {String(row.source || '')} · {id}
                          {row.catalog_number ? ` · ${String(row.catalog_number)}` : ''}
                        </div>
                      </div>
                      <select
                        value={pickChoice[id] || ''}
                        onChange={(e) =>
                          setPickChoice((current) => ({
                            ...current,
                            [id]: Number(e.target.value),
                          }))
                        }
                        style={{ minWidth: 280 }}
                        aria-label={`Pressing for ${id}`}
                      >
                        {pressings.map((choice) => (
                          <option
                            key={String(choice.pressing_id)}
                            value={Number(choice.pressing_id)}
                          >
                            {String(choice.label || choice.pressing_id)}
                          </option>
                        ))}
                      </select>
                      <button
                        type="button"
                        className="btn primary"
                        disabled={importBusy || !pickChoice[id]}
                        onClick={() => void landPick(id)}
                      >
                        Land pick
                      </button>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          <div>
            <h3>Pending confirm ({pendingRows.length})</h3>
            <DataGrid rows={pendingRows} columns={pendingColumns} height={280} />
          </div>
          <div>
            <h3>Purchased marks ({purchasedRows.length})</h3>
            <DataGrid rows={purchasedRows} columns={purchasedColumns} height={280} />
          </div>
        </section>
      )}

      {tab === 'spend' && data != null && !loading && <DataView payload={data} />}
    </div>
  )
}
