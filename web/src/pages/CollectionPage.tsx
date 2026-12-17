import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ColDef, ICellRendererParams } from 'ag-grid-community'
import BarChart from '../components/BarChart'
import type { BarDatum } from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import CollectionAnatomyEditor from '../components/CollectionAnatomyEditor'
import StatusBadge from '../components/StatusBadge'
import Tabs from '../components/Tabs'
import { useApi } from '../components/useApi'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import {
  anatomyGaps,
  closestUnfilledCopy,
  copyLabel,
  listingKey,
  listingKeyFromRow,
  shelfAnatomyFilled,
  type CollectionSaveNotice,
} from '../lib/collectionNav'
import { mediaLabelWithDiscCount } from '../lib/completeness'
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
  {
    field: 'identity_status',
    headerName: 'Identity',
    width: 118,
    cellRenderer: StatusBadge,
  },
  {
    field: 'recent_change_display',
    headerName: 'Status',
    width: 72,
    headerTooltip:
      '✓ anatomy filled · blank still open — same idea as Review marketplace sales',
    valueGetter: (p) => (shelfAnatomyFilled(p.data || {}) ? '✓' : ''),
    tooltipValueGetter: (p) => {
      const gaps = anatomyGaps(p.data || {})
      return gaps.length ? `Still open: ${gaps.join(', ')}` : 'Anatomy filled'
    },
    cellRenderer: StatusBadge,
  },
  { field: 'artist_name', headerName: 'Artist', width: 160 },
  { field: 'title', headerName: 'Title', width: 280, tooltipValueGetter: (p) => formatCell(p.value) },
  { field: 'seller', headerName: 'Seller', width: 120 },
  { field: 'catalog_number', headerName: 'Catalog #', width: 130 },
  {
    field: 'media_type',
    headerName: 'Media',
    width: 110,
    valueGetter: (p) =>
      mediaLabelWithDiscCount(
        p.data?.effective_media_type || p.data?.manual_media_type || p.data?.media_type,
        p.data?.manual_disc_count || p.data?.disc_count,
      ) || formatCell(p.data?.media_type),
  },
  { field: 'release_year', headerName: 'Year', width: 80 },
  { field: 'pressing_id', headerName: 'Pressing', width: 100 },
  { field: 'paid_amount', headerName: 'Paid', width: 100 },
  { field: 'paid_currency', headerName: 'Cur', width: 70 },
  { field: 'paid_usd', headerName: 'Item USD', width: 100 },
  { field: 'shipping_usd', headerName: 'Ship USD', width: 100 },
  { field: 'fees_usd', headerName: 'Fees USD', width: 100 },
  { field: 'landed_usd', headerName: 'Landed USD', width: 110 },
  { field: 'paid_on', headerName: 'Acquired', width: 110 },
  { field: 'delivered_on', headerName: 'Delivered', width: 110 },
  { field: 'manual_condition_media', headerName: 'Media cond.', width: 110 },
  { field: 'manual_condition_cover', headerName: 'Sleeve', width: 100 },
]

function purchasedFactGaps(row: Row | null | undefined): string[] {
  // Match the Facts column copy: purchase date + price. Delivered is shown
  // but optional — Discogs / mail stubs often lack a tracked delivery day.
  if (!row) return ['Purchase date', 'Price']
  const gaps: string[] = []
  const paidOn = row.manual_purchase_date || row.paid_on
  const price = row.manual_purchase_price ?? row.paid_amount
  if (paidOn == null || paidOn === '') gaps.push('Purchase date')
  if (price == null || price === '') gaps.push('Price')
  return gaps
}

function purchasedMoneyOrBlank(
  row: Row | null | undefined,
  field: 'shipping_usd' | 'tax_usd' | 'fees_usd' | 'landed_usd',
): string | number {
  const price = row?.manual_purchase_price ?? row?.paid_amount
  if (price == null || price === '') return ''
  const raw = row?.[field]
  if (raw == null || raw === '') return ''
  return raw as string | number
}

const purchasedColumns: ColDef[] = [
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'listing_id', headerName: 'Listing', width: 140 },
  {
    field: 'seller',
    headerName: 'Seller',
    width: 130,
    valueGetter: (p) => {
      const raw = String(p.data?.seller || '').trim()
      // Inventory stubs used marketplace name as seller — hide that noise.
      if (!raw || raw === p.data?.marketplace) return ''
      if (['log', 'discogs', 'typed', 'collection inventory'].includes(raw.toLowerCase())) {
        return ''
      }
      return raw
    },
    tooltipValueGetter: (p) => formatCell(p.value),
  },
  {
    field: 'purchase_facts_status',
    headerName: 'Facts',
    width: 110,
    headerTooltip: '✓ has purchase date + price · Incomplete still missing bill facts',
    valueGetter: (p) => (purchasedFactGaps(p.data).length ? '' : '✓'),
    tooltipValueGetter: (p) => {
      const gaps = purchasedFactGaps(p.data)
      return gaps.length ? `Still open: ${gaps.join(', ')}` : 'Purchase facts filled'
    },
    cellRenderer: (p: ICellRendererParams<Row>) => {
      const gaps = purchasedFactGaps(p.data)
      if (!gaps.length) {
        return <span className="status-glyph" aria-label="Complete">✓</span>
      }
      return <span className="status-badge status-warn">Incomplete</span>
    },
  },
  { field: 'artist', headerName: 'Artist', width: 140 },
  {
    field: 'title',
    headerName: 'Title',
    flex: 1,
    minWidth: 180,
    tooltipValueGetter: (p) => formatCell(p.value),
  },
  { field: 'catalog_number', headerName: 'Catalog #', width: 120 },
  {
    field: 'media_type',
    headerName: 'Media',
    width: 100,
    valueGetter: (p) =>
      mediaLabelWithDiscCount(p.data?.media_type, p.data?.disc_count) ||
      formatCell(p.data?.media_type),
  },
  {
    field: 'manual_purchase_date',
    headerName: 'Purchase date',
    width: 130,
    valueGetter: (p) => p.data?.manual_purchase_date || p.data?.paid_on || '',
  },
  {
    field: 'delivered_on',
    headerName: 'Delivered',
    width: 110,
    valueGetter: (p) => p.data?.manual_delivered_on || p.data?.delivered_on || '',
  },
  {
    field: 'manual_purchase_price',
    headerName: 'Price',
    width: 100,
    valueGetter: (p) => p.data?.manual_purchase_price ?? p.data?.paid_amount ?? '',
  },
  {
    field: 'manual_purchase_currency',
    headerName: 'Cur',
    width: 70,
    valueGetter: (p) => {
      const price = p.data?.manual_purchase_price ?? p.data?.paid_amount
      if (price == null || price === '') return ''
      return (
        p.data?.manual_purchase_currency || p.data?.paid_currency || ''
      )
    },
  },
  {
    field: 'shipping_usd',
    headerName: 'Ship USD',
    width: 100,
    valueGetter: (p) => purchasedMoneyOrBlank(p.data, 'shipping_usd'),
  },
  {
    field: 'tax_usd',
    headerName: 'Tax USD',
    width: 90,
    valueGetter: (p) => purchasedMoneyOrBlank(p.data, 'tax_usd'),
  },
  {
    field: 'fees_usd',
    headerName: 'Fees USD',
    width: 100,
    valueGetter: (p) => purchasedMoneyOrBlank(p.data, 'fees_usd'),
  },
  {
    field: 'landed_usd',
    headerName: 'Landed USD',
    width: 110,
    valueGetter: (p) => purchasedMoneyOrBlank(p.data, 'landed_usd'),
  },
  {
    field: 'manual_purchase_notes',
    headerName: 'Notes',
    flex: 1,
    minWidth: 160,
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
  const [shelfKey, setShelfKey] = useState(0)
  const [selectedShelf, setSelectedShelf] = useState<Row | null>(null)
  const [selectedPurchased, setSelectedPurchased] = useState<Row | null>(null)
  const [advanceNote, setAdvanceNote] = useState<string | null>(null)
  const [focusKey, setFocusKey] = useState<string | null>(null)
  const [spendPlatform, setSpendPlatform] = useState<
    'all' | 'ebay' | 'buyee' | 'recordcity' | 'discogs' | 'facebook'
  >('all')
  const { data, error, loading } = useApi(
    tab === 'acquisition'
      ? `/api/collection/acquisition?_=${acqKey}`
      : tab === 'shelf'
        ? `/api/collection/shelf?_=${shelfKey}`
        : tab === 'spend'
          ? `/api/collection/spend${qs({ grain })}`
          : `/api/collection/${tab}`,
  )
  // Tab that `data` belongs to. A tab click updates `tab` one commit before
  // useApi sets `loading`, while `data` is still the previous payload. Adopt
  // dataTab only after this tab has been seen loading, so that stale commit
  // cannot paint the old payload. Same-tab refresh never clears dataTab, so
  // the grid stays mounted while loading.
  const [dataTab, setDataTab] = useState<TabId | null>(null)
  const dataTabRequest = useRef<TabId | null>(null)
  useEffect(() => {
    if (loading) {
      dataTabRequest.current = tab
      return
    }
    if (data != null && dataTabRequest.current === tab) setDataTab(tab)
  }, [loading, data, tab])
  const [stats, setStats] = useState<Row | null>(null)
  const [statsError, setStatsError] = useState<string | null>(null)
  const [paste, setPaste] = useState('')
  const [importBusy, setImportBusy] = useState(false)
  const [importNote, setImportNote] = useState<string | null>(null)
  const [classifyStats, setClassifyStats] = useState<Row>({})
  const [pickRows, setPickRows] = useState<Row[]>([])
  const [pickChoice, setPickChoice] = useState<Record<string, number>>({})
  // Default on: Sync Buyee must re-read ingested packages so empty
  // delivered_on / shipping / tax on already-owned copies get filled.
  const [forceBuyee, setForceBuyee] = useState(true)
  const [manualWhere, setManualWhere] = useState('Facebook Marketplace')
  const [manualCatalog, setManualCatalog] = useState('')
  const [manualTitle, setManualTitle] = useState('')
  const [manualPaid, setManualPaid] = useState('')
  const [manualCurrency, setManualCurrency] = useState('USD')
  const [manualPaidOn, setManualPaidOn] = useState('')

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
  const incompletePurchaseFacts = useMemo(
    () => purchasedRows.filter((row) => purchasedFactGaps(row).length > 0).length,
    [purchasedRows],
  )
  const acqStats = ((data as Row | null)?.stats as Row) || {}

  const refreshAcquisition = useCallback(() => setAcqKey((value) => value + 1), [])
  // useApi sets loading inside an effect, so the commit that sets focusKey
  // still has loading false and the pre-refresh rows. Ignore that commit.
  const focusSawLoading = useRef(false)

  useEffect(() => {
    if (!focusKey) {
      focusSawLoading.current = false
      return
    }
    if (loading) {
      focusSawLoading.current = true
      return
    }
    if (!focusSawLoading.current) return
    if (tab === 'shelf') {
      const next = shelfRows.find((row) => listingKeyFromRow(row) === focusKey)
      if (next) {
        setSelectedShelf(next)
        setFocusKey(null)
      }
      return
    }
    if (tab === 'acquisition') {
      const next = purchasedRows.find((row) => listingKeyFromRow(row) === focusKey)
      if (next) {
        setSelectedPurchased(next)
        setFocusKey(null)
      }
    }
  }, [focusKey, tab, shelfRows, purchasedRows, loading])

  function handleAnatomySaved(rows: Row[], setSelected: (row: Row | null) => void) {
    return (notice?: CollectionSaveNotice) => {
      if (tab === 'shelf') setShelfKey((value) => value + 1)
      else refreshAcquisition()

      if (notice?.overlay && notice.marketplace && notice.listingId) {
        const savedKey = listingKey(notice.marketplace, notice.listingId)
        const current = rows.find((row) => listingKeyFromRow(row) === savedKey)
        if (current) {
          setSelected({ ...current, ...notice.overlay })
        } else {
          setSelected(notice.overlay)
        }
      }

      if (!notice?.advance || !notice.complete) {
        if (notice?.marketplace && notice?.listingId) {
          setFocusKey(listingKey(notice.marketplace, notice.listingId))
        }
        setAdvanceNote(notice?.message || null)
        return
      }
      const savedKey = listingKey(notice.marketplace, notice.listingId)
      const current = rows.find((row) => listingKeyFromRow(row) === savedKey)
      if (!current) {
        setAdvanceNote(notice.message || 'Saved. This copy is filled.')
        return
      }
      // Treat the saved overlay as filled when scanning neighbors.
      const scanned = rows.map((row) =>
        listingKeyFromRow(row) === listingKeyFromRow(current) && notice.overlay
          ? { ...row, ...notice.overlay }
          : row,
      )
      const next = closestUnfilledCopy(scanned, current)
      if (!next) {
        setAdvanceNote('Saved. This copy is filled. Every other copy here is filled.')
        setSelected({ ...current, ...(notice.overlay || {}) })
        return
      }
      setAdvanceNote(`Saved. This copy is filled. Next open: ${copyLabel(next)}`)
      setSelected(next)
      setFocusKey(listingKeyFromRow(next))
    }
  }

  async function runImport(raw?: string) {
    const text = (raw ?? paste).trim()
    if (!text) {
      setImportNote('Paste or upload a purchase page first.')
      return
    }
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/paste', {
        method: 'POST',
        body: JSON.stringify({ text }),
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

  async function onPurchaseFiles(files: FileList | null) {
    if (!files?.length) return
    setImportNote(null)
    try {
      const chunks: string[] = []
      let skipped = 0
      for (const file of Array.from(files)) {
        const name = file.name.toLowerCase()
        const textLike =
          name.endsWith('.html') ||
          name.endsWith('.htm') ||
          name.endsWith('.txt') ||
          name.endsWith('.csv') ||
          name.endsWith('.tsv') ||
          file.type.startsWith('text/') ||
          file.type === 'application/json' ||
          file.type === ''
        if (!textLike) {
          skipped += 1
          continue
        }
        chunks.push(await file.text())
      }
      const combined = [...chunks, paste].map((part) => part.trim()).filter(Boolean).join('\n\n')
      if (!combined) {
        setImportNote(
          skipped
            ? 'No readable text — upload HTML/CSV/text (screenshot OCR stays on Streamlit for now).'
            : 'No readable text in the selected files.',
        )
        return
      }
      setPaste(combined)
      await runImport(combined)
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Upload failed')
    }
  }

  async function runManualLog() {
    setImportBusy(true)
    setImportNote(null)
    try {
      const paidRaw = manualPaid.trim()
      const result = await fetchJson<Row>('/api/collection/import/manual', {
        method: 'POST',
        body: JSON.stringify({
          where: manualWhere.trim() || 'Logged',
          catalog: manualCatalog.trim(),
          title: manualTitle.trim(),
          paid: paidRaw ? Number(paidRaw) : null,
          currency: manualCurrency.trim() || 'USD',
          paid_on: manualPaidOn.trim() || null,
        }),
      })
      setImportNote(String(result.note || 'Queued.'))
      if (result.ok) {
        setManualCatalog('')
        setManualTitle('')
        setManualPaid('')
        refreshAcquisition()
      }
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Manual add failed')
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
    if (
      !window.confirm(
        `Discard all ${pendingRows.length} pending row(s) without ingesting?\n\n` +
          'To move them into Purchased marks, cancel and use Apply pending instead.',
      )
    ) {
      return
    }
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/pending', { method: 'DELETE' })
      setImportNote(String(result.note || 'Discarded pending (not ingested).'))
      setClassifyStats({})
      refreshAcquisition()
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Discard failed')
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

  async function runDiscogsMatch() {
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/shelf/discogs-match', {
        method: 'POST',
      })
      setImportNote(String(result.note || 'Discogs match finished.'))
      setShelfKey((value) => value + 1)
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Discogs match failed')
    } finally {
      setImportBusy(false)
    }
  }

  async function headedSync(source: 'ebay' | 'buyee') {
    setImportBusy(true)
    setImportNote(
      source === 'ebay'
        ? 'Opening headed eBay… If Chrome asks to sign in, finish login there — sync waits up to ~10 minutes, then continues.'
        : 'Opening headed Buyee… If Chrome asks to sign in, finish login there — sync waits up to ~10 minutes, then continues.',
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
      { field: 'delivered_on', headerName: 'Delivered', width: 110 },
      { field: 'catalog_number', headerName: 'Catalog', width: 110 },
      { field: 'condition_media', headerName: 'Media', width: 90 },
      { field: 'condition_cover', headerName: 'Sleeve', width: 90 },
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
              <span className="muted small">CDs</span>
              <strong>{formatCell(formatCounts.cd)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Cassettes</span>
              <strong>{formatCell(formatCounts.cassette)}</strong>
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

          {tab === 'shelf' && (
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
          )}
          {statsError && tab !== 'shelf' && (
            <p className="error">{statsError}</p>
          )}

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

      {loading && (data == null || dataTab !== tab) && (
        <p className="muted">Loading…</p>
      )}
      {error && <p className="error">{error}</p>}
      {tab === 'shelf' && (
        <div className="toolbar" style={{ marginBottom: '0.45rem' }}>
          <button
            type="button"
            className="btn"
            disabled={importBusy}
            onClick={() => void runDiscogsMatch()}
          >
            Match shelf with Discogs
          </button>
          {importNote && tab === 'shelf' && (
            <span className="muted small">{importNote}</span>
          )}
        </div>
      )}

      {tab === 'shelf' && dataTab === 'shelf' && data != null && !error && (
        <>
          <div className="review-grid">
            <DataGrid
              rows={shelfRows}
              columns={shelfColumns}
              height={420}
              onRowClick={(row) => setSelectedShelf(row)}
              getRowId={(row) => `${row.marketplace}:${row.listing_id}`}
              selectedRowId={
                selectedShelf
                  ? `${selectedShelf.marketplace}:${selectedShelf.listing_id}`
                  : null
              }
            />
          </div>
          {advanceNote && tab === 'shelf' && (
            <p className="ok small" style={{ marginTop: '0.45rem' }}>
              {advanceNote}
            </p>
          )}
          <CollectionAnatomyEditor
            row={selectedShelf}
            emptyHint="Select a shelf row to look up Discogs and fill conditions — same menu as Review marketplace sales."
            onSaved={handleAnatomySaved(shelfRows, setSelectedShelf)}
          />
        </>
      )}

      {tab === 'acquisition' && dataTab === 'acquisition' && data != null && !error && (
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
            <div className="stat-chip">
              <span className="muted small">Missing bill facts</span>
              <strong title="Purchase date, delivered, or price still empty">
                {incompletePurchaseFacts}
              </strong>
            </div>
          </div>

          <div className="panel-card">
            <h3>Bring in purchases</h3>
            <p className="muted small">
              Upload or paste a Buyee/eBay/Record City/Discogs order page, a Where/Catalog CSV, or
              a year-by-year collection inventory (J1/J2 Jerry Facebook lots + discogs: lines). Or
              run headed sync — if Chrome asks you to sign in, finish login there; sync waits up to
              ~10 minutes then continues. Overlaps already on the shelf fill empty delivery/cost and
              drop into Pending confirm. Inspect the batch, then Apply pending — fills empty facts on
              matches, lands ready rows, dismisses junk (blanks only; never overwrites). Pick a
              Discogs pressing when prompted for ambiguous new copies.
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
                Re-read already ingested Buyee packages (fills empty delivery/cost)
              </label>
            </div>
            <div className="toolbar" style={{ marginBottom: '0.45rem' }}>
              <label className="btn">
                Upload purchase file(s)
                <input
                  type="file"
                  accept=".html,.htm,.txt,.csv,.tsv,text/*,application/json"
                  multiple
                  disabled={importBusy}
                  onChange={(e) => {
                    const files = e.target.files
                    e.target.value = ''
                    void onPurchaseFiles(files)
                  }}
                  style={{ display: 'none' }}
                />
              </label>
              <span className="muted small">HTML / CSV / text — same parse path as paste</span>
            </div>
            <textarea
              value={paste}
              onChange={(e) => setPaste(e.target.value)}
              rows={5}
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
                className="btn primary"
                disabled={importBusy || pendingRows.length === 0}
                onClick={() => void landReady()}
                title="Correct way to finish the batch: fill blanks on matches, land ready rows, dismiss junk"
              >
                Apply pending → Purchased
              </button>
              <button
                type="button"
                className="btn"
                disabled={importBusy || pendingRows.length === 0}
                onClick={() => void clearPending()}
                title="Wipe the queue without ingesting — does not write Purchased marks"
              >
                Discard pending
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


          <div className="panel-card">
            <h3>Log one copy (Facebook / private / shop)</h3>
            <p className="muted small">
              Same hand-entry path as Streamlit — use this when there is no eBay/Buyee/Record City
              bill. Source text becomes the marketplace label (e.g. Facebook Marketplace).
            </p>
            <div className="toolbar" style={{ flexWrap: 'wrap', gap: '0.5rem', marginBottom: '0.45rem' }}>
              <label className="field inline-field">
                <span>Where</span>
                <input
                  value={manualWhere}
                  onChange={(e) => setManualWhere(e.target.value)}
                  placeholder="Facebook Marketplace"
                  aria-label="Where it came from"
                />
              </label>
              <label className="field inline-field">
                <span>Catalog</span>
                <input
                  value={manualCatalog}
                  onChange={(e) => setManualCatalog(e.target.value)}
                  placeholder="MRM-1002"
                  aria-label="Catalog number"
                />
              </label>
              <label className="field inline-field" style={{ flex: '1 1 14rem' }}>
                <span>Title</span>
                <input
                  value={manualTitle}
                  onChange={(e) => setManualTitle(e.target.value)}
                  placeholder="Album title if no catalog"
                  aria-label="Title"
                  style={{ width: '100%' }}
                />
              </label>
              <label className="field inline-field">
                <span>Paid</span>
                <input
                  value={manualPaid}
                  onChange={(e) => setManualPaid(e.target.value)}
                  placeholder="0.00"
                  aria-label="Paid amount"
                />
              </label>
              <label className="field inline-field">
                <span>Cur</span>
                <input
                  value={manualCurrency}
                  onChange={(e) => setManualCurrency(e.target.value.toUpperCase())}
                  placeholder="USD"
                  aria-label="Currency"
                  style={{ width: '4.5rem' }}
                />
              </label>
              <label className="field inline-field">
                <span>Acquired</span>
                <input
                  type="date"
                  value={manualPaidOn}
                  onChange={(e) => setManualPaidOn(e.target.value)}
                  aria-label="Acquisition date"
                />
              </label>
              <button
                type="button"
                className="btn primary"
                disabled={
                  importBusy || (!manualCatalog.trim() && !manualTitle.trim())
                }
                onClick={() => void runManualLog()}
              >
                Queue manual copy
              </button>
            </div>
          </div>

          {pickRows.length > 0 && (
            <div className="panel-card">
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
            <p className="muted small" style={{ marginTop: 0 }}>
              Holding bay after sync/paste. When the batch looks right, use{' '}
              <strong>Apply pending → Purchased</strong> below to finish (fill blanks, land
              ready, drop junk). Row <strong>Dismiss</strong> drops one without ingesting.{' '}
              <strong>Discard pending</strong> (above) wipes the queue without writing Purchased
              marks.
            </p>
            <div className="toolbar" style={{ marginBottom: '0.45rem' }}>
              <button
                type="button"
                className="btn primary"
                disabled={importBusy || pendingRows.length === 0}
                onClick={() => void landReady()}
                title="Finish this batch: fill blanks on matches, land ready rows, dismiss junk"
              >
                Apply pending → Purchased
              </button>
              {importNote && tab === 'acquisition' && (
                <span className="muted small">{importNote}</span>
              )}
            </div>
            <DataGrid rows={pendingRows} columns={pendingColumns} height={280} />
          </div>
          <div>
            <h3>
              Purchased marks ({purchasedRows.length}
              {incompletePurchaseFacts
                ? ` · ${incompletePurchaseFacts} incomplete`
                : ''}
              )
            </h3>
            {incompletePurchaseFacts > 0 ? (
              <p className="muted small">
                Incomplete <code>log:</code> stubs sort last so eBay/Buyee bills stay
                visible. Most empty rows are inventory twins waiting for a shop match;
                Discogs-only copies (e.g. AWK-014, LS-2162) stay incomplete until you
                fill them separately. Open a row to edit Purchase facts.
              </p>
            ) : null}
            <div className="review-grid">
              <DataGrid
                rows={purchasedRows}
                columns={purchasedColumns}
                height={280}
                onRowClick={(row) => setSelectedPurchased(row)}
                getRowId={(row) => `${row.marketplace}:${row.listing_id}`}
                selectedRowId={
                  selectedPurchased
                    ? `${selectedPurchased.marketplace}:${selectedPurchased.listing_id}`
                    : null
                }
              />
            </div>
            {advanceNote && tab === 'acquisition' && (
              <p className="ok small" style={{ marginTop: '0.45rem' }}>
                {advanceNote}
              </p>
            )}
            <CollectionAnatomyEditor
              row={selectedPurchased}
              emptyHint="Select a purchased mark to look up Discogs and fill conditions — same menu as Review marketplace sales."
              onSaved={(notice) => {
                handleAnatomySaved(purchasedRows, setSelectedPurchased)(notice)
                setShelfKey((value) => value + 1)
              }}
            />
          </div>
        </section>
      )}

      {tab === 'spend' && dataTab === 'spend' && data != null && !error && (
        <SpendPanel
          payload={data as Row}
          grain={grain}
          onGrain={setGrain}
          platform={spendPlatform}
          onPlatform={setSpendPlatform}
        />
      )}
    </div>
  )
}

const SPEND_MARKETS = [
  { id: 'all', label: 'All platforms' },
  { id: 'ebay', label: 'eBay' },
  { id: 'buyee', label: 'Buyee' },
  { id: 'recordcity', label: 'Record City' },
  { id: 'discogs', label: 'Discogs' },
  { id: 'facebook', label: 'Facebook' },
] as const

type SpendPlatform = (typeof SPEND_MARKETS)[number]['id']

function moneyUsd(value: unknown): string {
  const amount = Number(value)
  if (!Number.isFinite(amount)) return '—'
  return `$${amount.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

function SpendPanel({
  payload,
  grain,
  onGrain,
  platform,
  onPlatform,
}: {
  payload: Row
  grain: 'week' | 'month' | 'year'
  onGrain: (value: 'week' | 'month' | 'year') => void
  platform: SpendPlatform
  onPlatform: (value: SpendPlatform) => void
}) {
  const rows = useMemo(() => extractRows(payload).rows, [payload])
  const rollups = (payload.rollups as Row) || {}
  const periods = Array.isArray(payload.periods) ? (payload.periods as Row[]) : []
  const filtered = useMemo(() => {
    if (platform === 'all') return rows
    return rows.filter((row) => String(row.marketplace || '').toLowerCase() === platform)
  }, [rows, platform])
  const overall = useMemo(() => {
    if (platform === 'all') return (rollups.overall as Row) || {}
    return (rollups[platform] as Row) || {}
  }, [rollups, platform])
  const byMarketBars = useMemo(() => {
    const markets = ['ebay', 'buyee', 'recordcity', 'discogs', 'facebook'] as const
    const labels = {
      ebay: 'eBay',
      buyee: 'Buyee',
      recordcity: 'Record City',
      discogs: 'Discogs',
      facebook: 'Facebook',
    }
    const buckets = [
      { key: 'item_usd', label: 'Item' },
      { key: 'shipping_usd', label: 'Shipping' },
      { key: 'tax_usd', label: 'Tax' },
      { key: 'fees_usd', label: 'Fees' },
    ]
    return buckets.map((bucket) => ({
      title: bucket.label,
      data: markets.map((market) => ({
        label: labels[market],
        value: Number(((rollups[market] as Row) || {})[bucket.key]) || 0,
      })),
    }))
  }, [rollups])
  const periodBars = useMemo(() => {
    const wanted = new Set(
      platform === 'all'
        ? filtered.map((row) => `${row.marketplace}:${row.listing_id}`)
        : filtered.map((row) => `${row.marketplace}:${row.listing_id}`),
    )
    // Period series is pre-aggregated for all spend markets; when filtering a
    // platform, rebuild from filtered rows.
    if (platform === 'all') {
      const byPeriod = new Map<string, number>()
      for (const point of periods) {
        const key = String(point.period || point.period_key || '')
        byPeriod.set(key, (byPeriod.get(key) || 0) + (Number(point.usd) || 0))
      }
      return [...byPeriod.entries()].map(([label, value]) => ({ label, value }))
    }
    const byPeriod = new Map<string, number>()
    for (const row of filtered) {
      const paidOn = String(row.paid_on || '').slice(0, 10)
      if (!paidOn) continue
      let key = paidOn.slice(0, 7)
      if (grain === 'year') key = paidOn.slice(0, 4)
      if (grain === 'week') key = paidOn
      const landed = Number(row.purchase_total_usd) || 0
      byPeriod.set(key, (byPeriod.get(key) || 0) + landed)
    }
    void wanted
    return [...byPeriod.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([label, value]) => ({ label, value }))
  }, [periods, filtered, platform, grain])
  const buyeeDetail = useMemo(() => {
    const block = (rollups.buyee as Row) || {}
    return [
      { label: 'Domestic shipping', value: Number(block.shipping_domestic_usd) || 0 },
      { label: 'International shipping', value: Number(block.shipping_international_usd) || 0 },
      { label: 'Customs', value: Number(block.tax_customs_usd) || 0 },
      { label: 'Plan fee', value: Number(block.fee_plan_usd) || 0 },
      { label: 'Service fee', value: Number(block.fee_service_usd) || 0 },
      { label: 'Clearance', value: Number(block.fee_clearance_usd) || 0 },
    ].filter((row) => row.value > 0)
  }, [rollups])
  const spendColumns: ColDef[] = [
    { field: 'paid_on', headerName: 'Paid on', width: 110 },
    { field: 'marketplace', headerName: 'Marketplace', width: 120 },
    { field: 'listing_id', headerName: 'Listing', width: 140 },
    {
      field: 'title',
      headerName: 'Title',
      flex: 1,
      minWidth: 180,
      tooltipValueGetter: (p) => formatCell(p.value),
    },
    { field: 'item_amount_usd', headerName: 'Item', width: 100 },
    { field: 'shipping_amount_usd', headerName: 'Shipping', width: 110 },
    { field: 'tax_amount_usd', headerName: 'Tax', width: 90 },
    { field: 'fee_amount_usd', headerName: 'Fees', width: 90 },
    { field: 'purchase_total_usd', headerName: 'Landed', width: 110 },
  ]

  return (
    <section className="stack" style={{ gap: '0.85rem' }}>
      <p className="muted small" style={{ maxWidth: '40rem' }}>
        Item, shipping, tax, and Buyee proxy fees in USD — same buckets as Streamlit Spend. Record
        City bulk lots keep estimated shipping split across the order.
      </p>
      <div className="toolbar">
        <span className="muted small">When</span>
        {(['week', 'month', 'year'] as const).map((value) => (
          <button
            key={value}
            type="button"
            className={grain === value ? 'btn primary' : 'btn'}
            onClick={() => onGrain(value)}
          >
            {value[0].toUpperCase() + value.slice(1)}
          </button>
        ))}
        <span className="muted small" style={{ marginLeft: '0.75rem' }}>
          Platform
        </span>
        {SPEND_MARKETS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={platform === item.id ? 'btn primary' : 'btn'}
            onClick={() => onPlatform(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>
      <div className="stat-row">
        <div className="stat-chip">
          <span className="muted small">Item only</span>
          <strong>{moneyUsd(overall.item_usd)}</strong>
        </div>
        <div className="stat-chip">
          <span className="muted small">Shipping</span>
          <strong>{moneyUsd(overall.shipping_usd)}</strong>
        </div>
        <div className="stat-chip">
          <span className="muted small">Tax</span>
          <strong>{moneyUsd(overall.tax_usd)}</strong>
        </div>
        <div className="stat-chip">
          <span className="muted small">Fees</span>
          <strong>{moneyUsd(overall.fees_usd)}</strong>
        </div>
        <div className="stat-chip">
          <span className="muted small">Landed</span>
          <strong>{moneyUsd(overall.landed_usd)}</strong>
        </div>
      </div>
      <div className="chart-grid">
        <BarChart
          title="Overall cost mix"
          data={[
            { label: 'Item only', value: Number(overall.item_usd) || 0 },
            { label: 'Shipping', value: Number(overall.shipping_usd) || 0 },
            { label: 'Tax', value: Number(overall.tax_usd) || 0 },
            { label: 'Fees', value: Number(overall.fees_usd) || 0 },
          ]}
        />
        {byMarketBars.map((chart) => (
          <BarChart key={chart.title} title={`${chart.title} by shop`} data={chart.data} />
        ))}
        <BarChart title={`Landed by ${grain}`} data={periodBars} />
        {buyeeDetail.length > 0 && (
          <BarChart title="Buyee fee detail" data={buyeeDetail} horizontal />
        )}
      </div>
      <DataGrid rows={filtered} columns={spendColumns} height={420} />
    </section>
  )
}
