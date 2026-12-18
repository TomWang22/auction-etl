import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { ColDef, ICellRendererParams } from 'ag-grid-community'
import BarChart from '../components/BarChart'
import type { BarDatum } from '../components/BarChart'
import DataGrid from '../components/DataGrid'
import CollectionAnatomyEditor from '../components/CollectionAnatomyEditor'
import StatusBadge from '../components/StatusBadge'
import ThumbCell from '../components/ThumbCell'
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
import { isMatchedIdentity } from '../lib/reviewNav'
import { extractRows, formatCell } from '../lib/rows'

/** No pressing / open identity — user still needs to pick a Discogs release. */
function needsDiscogsPick(row: Row | null | undefined): boolean {
  if (!row) return false
  const pressing = row.pressing_id
  if (pressing == null || pressing === '') return true
  return !isMatchedIdentity(row.identity_status)
}

type ImportRecovery = { shop: string; steps: string[] }

/** Plain-English recovery when paste/upload/sync fails — not exception voice. */
function importRecoveryFor(message: string, kind: 'paste' | 'upload' | 'sync'): ImportRecovery {
  const text = message.toLowerCase()
  if (text.includes('buyee') || (kind === 'sync' && text.includes('buyee'))) {
    return {
      shop: 'Buyee',
      steps: [
        'Open the Buyee order or package page in Chrome while signed in.',
        'File → Save Page As… → Webpage, Complete (or HTML only).',
        'Upload that .html here, or paste the page text — not a screenshot.',
        'If Bring in Buyee orders is stuck, leave the Chrome window open until this page says Done.',
      ],
    }
  }
  if (text.includes('ebay') || (kind === 'sync' && text.includes('ebay'))) {
    return {
      shop: 'eBay',
      steps: [
        'Open Purchase history or the order details page while signed in.',
        'Save the page as HTML, or select the order table and copy → paste here.',
        'Avoid “Listing is easy…” chrome pages — those are not orders.',
        'For Bring in eBay orders: sign in in the Chrome window that opens; do not close it early.',
      ],
    }
  }
  if (text.includes('record') || text.includes('recordcity')) {
    return {
      shop: 'Record City',
      steps: [
        'Open the invoice / order confirmation in the browser.',
        'Copy the order text (or save as HTML) and paste it into Bring in.',
        'Catalog numbers like MR 3037 help matching — include them when you can.',
      ],
    }
  }
  if (
    text.includes('inventory') ||
    text.includes('csv') ||
    text.includes('tsv') ||
    text.includes('where')
  ) {
    return {
      shop: 'Inventory list',
      steps: [
        'Use a text/CSV list with catalog or title per line (not a photo of a notebook).',
        'Only have a photo? Use Queue manual copy below — type the catalog or title one line at a time.',
        'Year-by-year lists and discogs: lines are OK — paste the whole block once.',
        'Unpaid re-pastes of the same stub are skipped on purpose so you do not get twins.',
      ],
    }
  }
  if (kind === 'upload') {
    return {
      shop: 'Upload',
      steps: [
        'Use .html, .htm, .txt, .csv, or .tsv — not PNG/JPG screenshots.',
        'If you only have a screenshot, open the real order page and Save As HTML — or Queue manual copy with catalog/title.',
        'You can also paste the page text into the box below the upload button.',
      ],
    }
  }
  return {
    shop: 'Purchase paste',
    steps: [
      'Paste text from an eBay, Buyee, Record City, or Discogs order page — not a cropped screenshot.',
      'Or upload Save As HTML from that order page.',
      'Empty paste / “no purchases found” usually means the page was a login wall or seller promo, not an order.',
    ],
  }
}

/** Same API tab ids; labels are collector jobs (owned / condition / spend). */
const TABS = [
  { id: 'acquisition', label: 'My records' },
  { id: 'shelf', label: 'Condition' },
  { id: 'spend', label: 'Spending' },
] as const
type TabId = (typeof TABS)[number]['id']

type AcqFocus = 'all' | 'bring_in' | 'batch' | 'discogs' | 'incomplete'

const ACQ_STEPS: Array<{ id: AcqFocus; label: string; hint: string }> = [
  {
    id: 'bring_in',
    label: '1 · Bring in',
    hint: 'Paste, upload, or sync shop bills into the holding bay',
  },
  {
    id: 'batch',
    label: '2 · Check batch',
    hint: 'Inspect pending rows, then Apply to owned records',
  },
  {
    id: 'discogs',
    label: '3 · Match Discogs',
    hint: 'Open owned copies that still need a Discogs pick',
  },
  {
    id: 'incomplete',
    label: '4 · Bill facts',
    hint: 'Fill missing purchase date or price on owned copies',
  },
]

const shelfColumns: ColDef[] = [
  {
    field: 'listing_image_url',
    headerName: 'Photo',
    width: 64,
    cellRenderer: ThumbCell,
    sortable: false,
    filter: false,
    valueGetter: (p) => p.data?.listing_image_url || p.data?.image_url || '',
  },
  {
    field: 'discogs_thumb_url',
    headerName: 'Discogs',
    width: 64,
    cellRenderer: ThumbCell,
    sortable: false,
    filter: false,
  },
  { field: 'marketplace', headerName: 'Marketplace', width: 120 },
  { field: 'listing_id', headerName: 'Listing', width: 140 },
  {
    field: 'identity_status',
    headerName: 'Discogs match',
    width: 130,
    headerTooltip:
      'Pick Discogs = still need a release · Confirm Discogs = ambiguous candidates · Matched = done',
    valueGetter: (p) =>
      p.data?.identity_status || (needsDiscogsPick(p.data) ? 'unmatched' : ''),
    cellRenderer: StatusBadge,
  },
  {
    field: 'recent_change_display',
    headerName: 'Condition',
    width: 88,
    headerTooltip:
      '✓ condition checklist filled · blank still open — same idea as Review marketplace sales',
    valueGetter: (p) => (shelfAnatomyFilled(p.data || {}) ? '✓' : ''),
    tooltipValueGetter: (p) => {
      const gaps = anatomyGaps(p.data || {})
      return gaps.length ? `Still open: ${gaps.join(', ')}` : 'Condition filled'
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
  {
    field: 'landed_usd',
    headerName: 'Paid all-in',
    width: 110,
    headerTooltip: 'Item + shipping + tax + fees in USD',
  },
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
  {
    field: 'listing_image_url',
    headerName: 'Photo',
    width: 64,
    cellRenderer: ThumbCell,
    sortable: false,
    filter: false,
    valueGetter: (p) => p.data?.listing_image_url || p.data?.image_url || '',
  },
  {
    field: 'discogs_thumb_url',
    headerName: 'Discogs',
    width: 64,
    cellRenderer: ThumbCell,
    sortable: false,
    filter: false,
  },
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
        return <span className="status-badge status-warn">Missing facts</span>
    },
  },
  {
    field: 'identity_status',
    headerName: 'Discogs match',
    width: 130,
    headerTooltip:
      'Pick Discogs = still need a release · Confirm Discogs = ambiguous candidates · Matched = done',
    valueGetter: (p) =>
      p.data?.identity_status || (needsDiscogsPick(p.data) ? 'unmatched' : ''),
    cellRenderer: StatusBadge,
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
    headerName: 'Paid all-in',
    width: 110,
    headerTooltip: 'Item + shipping + tax + fees in USD',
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
  const [tab, setTab] = useState<TabId>('acquisition')
  const [grain, setGrain] = useState<'week' | 'month' | 'year'>('year')
  const [acqKey, setAcqKey] = useState(0)
  const [shelfKey, setShelfKey] = useState(0)
  const [selectedShelf, setSelectedShelf] = useState<Row | null>(null)
  const [selectedPurchased, setSelectedPurchased] = useState<Row | null>(null)
  const [advanceNote, setAdvanceNote] = useState<string | null>(null)
  const [focusKey, setFocusKey] = useState<string | null>(null)
  const [acqFocus, setAcqFocus] = useState<AcqFocus>('all')
  /** Cover pile is default for Need Discogs; table stays for power users. */
  const [discogsView, setDiscogsView] = useState<'covers' | 'table'>('covers')
  const [batchResult, setBatchResult] = useState<{
    headline: string
    note: string
    filled: number
    landed: number
    owned: number
    pendingLeft: number
    junk: number
  } | null>(null)
  /** Anatomy auto-jump to next open copy — off by default so place is not lost. */
  const [autoAdvance, setAutoAdvance] = useState(false)
  const [syncShop, setSyncShop] = useState<'ebay' | 'buyee' | null>(null)
  const [syncPhase, setSyncPhase] = useState<
    'idle' | 'confirm' | 'waiting_login' | 'reading' | 'done' | 'error'
  >('idle')
  const [syncDetail, setSyncDetail] = useState<string | null>(null)
  const [importRecovery, setImportRecovery] = useState<ImportRecovery | null>(null)
  const [conditionView, setConditionView] = useState<'covers' | 'table'>('covers')
  const [conditionFocus, setConditionFocus] = useState<'open' | 'all'>('open')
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
  const openConditionRows = useMemo(
    () => shelfRows.filter((row) => !shelfAnatomyFilled(row)),
    [shelfRows],
  )
  const conditionRows = useMemo(
    () => (conditionFocus === 'open' ? openConditionRows : shelfRows),
    [conditionFocus, openConditionRows, shelfRows],
  )
  const breakdown = (stats?.breakdown as Row) || {}
  const formatCounts = (stats?.format_counts as Row) || {}
  const yearSpan = (stats?.year_span as Row) || {}

  const acquisitionRows = useMemo(() => extractRows(data).rows, [data])
  const pendingRows = useMemo(
    () => acquisitionRows.filter((row) => String(row.queue || '') === 'pending'),
    [acquisitionRows],
  )
  const allPurchasedRows = useMemo(() => {
    const rows = acquisitionRows.filter(
      (row) => String(row.queue || '') === 'purchased',
    )
    // Surface Discogs picks first so they are not buried under matched bills.
    return [...rows].sort((a, b) => {
      const aPick = needsDiscogsPick(a) ? 0 : 1
      const bPick = needsDiscogsPick(b) ? 0 : 1
      if (aPick !== bPick) return aPick - bPick
      return 0
    })
  }, [acquisitionRows])
  const incompletePurchaseFacts = useMemo(
    () => allPurchasedRows.filter((row) => purchasedFactGaps(row).length > 0).length,
    [allPurchasedRows],
  )
  const needDiscogsPickCount = useMemo(
    () => allPurchasedRows.filter((row) => needsDiscogsPick(row)).length,
    [allPurchasedRows],
  )
  const purchasedRows = useMemo(() => {
    if (acqFocus === 'discogs') {
      return allPurchasedRows.filter((row) => needsDiscogsPick(row))
    }
    if (acqFocus === 'incomplete') {
      return allPurchasedRows.filter((row) => purchasedFactGaps(row).length > 0)
    }
    return allPurchasedRows
  }, [allPurchasedRows, acqFocus])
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
      const next = allPurchasedRows.find((row) => listingKeyFromRow(row) === focusKey)
      if (next) {
        setSelectedPurchased(next)
        setFocusKey(null)
      }
    }
  }, [focusKey, tab, shelfRows, allPurchasedRows, loading])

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

      if (!notice?.advance || !notice.complete || !autoAdvance) {
        if (notice?.marketplace && notice?.listingId) {
          setFocusKey(listingKey(notice.marketplace, notice.listingId))
        }
        const stay =
          Boolean(notice?.advance && notice?.complete && !autoAdvance) &&
          !notice?.message
        setAdvanceNote(
          notice?.message ||
            (stay
              ? 'Saved. Staying on this copy — turn on Auto-advance to jump next.'
              : null),
        )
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
      const note = 'Paste or upload a purchase page first.'
      setImportNote(note)
      setImportRecovery(importRecoveryFor(note, 'paste'))
      return
    }
    setImportBusy(true)
    setImportNote(null)
    setImportRecovery(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/paste', {
        method: 'POST',
        body: JSON.stringify({ text }),
      })
      const note = String(result.note || 'Queued.')
      setImportNote(note)
      if (result.ok) {
        setPaste('')
        setImportRecovery(null)
        setAcqFocus('batch')
        refreshAcquisition()
      } else {
        setImportRecovery(importRecoveryFor(note, 'paste'))
      }
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Import failed'
      setImportNote(message)
      setImportRecovery(importRecoveryFor(message, 'paste'))
    } finally {
      setImportBusy(false)
    }
  }

  async function onPurchaseFiles(files: FileList | null) {
    if (!files?.length) return
    setImportNote(null)
    setImportRecovery(null)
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
        const note = skipped
          ? 'No readable text — upload HTML/CSV/text (screenshots are not read here).'
          : 'No readable text in the selected files.'
        setImportNote(note)
        setImportRecovery(importRecoveryFor(note, 'upload'))
        return
      }
      setPaste(combined)
      await runImport(combined)
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Upload failed'
      setImportNote(message)
      setImportRecovery(importRecoveryFor(message, 'upload'))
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
      setImportNote(String(result.note || 'Removed from batch.'))
      refreshAcquisition()
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Remove from batch failed')
    } finally {
      setImportBusy(false)
    }
  }

  async function clearPending() {
    if (
      !window.confirm(
        `Abandon this whole batch of ${pendingRows.length} row(s) without making owned records?\n\n` +
          'To keep them as owned, cancel and use Apply batch → owned instead.',
      )
    ) {
      return
    }
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/pending', { method: 'DELETE' })
      setImportNote(String(result.note || 'Abandoned batch (not ingested).'))
      setClassifyStats({})
      refreshAcquisition()
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Abandon batch failed')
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
      const filled = Number(result.filled || result.backfilled || 0) || 0
      const landed = Number(result.landed || 0) || 0
      const owned = Number(result.owned || 0) || 0
      const pendingLeft = Number(result.pending || 0) || 0
      const junk = Number(result.junk || 0) || 0
      const note = String(result.note || 'Done.')
      setImportNote(note)
      setBatchResult({
        headline: 'Batch applied',
        note,
        filled,
        landed,
        owned,
        pendingLeft,
        junk,
      })
      setClassifyStats({})
      setPickRows([])
      if (pendingLeft > 0) setAcqFocus('batch')
      else if (landed + owned + filled > 0) setAcqFocus('discogs')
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
      setImportNote('Pick a Discogs release first.')
      return
    }
    setImportBusy(true)
    setImportNote(null)
    try {
      const result = await fetchJson<Row>('/api/collection/import/land-pick', {
        method: 'POST',
        body: JSON.stringify({ external_id: externalId, pressing_id: pressingId }),
      })
      setImportNote(String(result.note || 'Used that Discogs release.'))
      setPickRows((rows) => rows.filter((row) => String(row.external_id || '') !== externalId))
      refreshAcquisition()
    } catch (e) {
      setImportNote(e instanceof Error ? e.message : 'Could not use that Discogs release')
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

  function beginHeadedSync(source: 'ebay' | 'buyee') {
    setAcqFocus('bring_in')
    setSyncShop(source)
    setSyncPhase('confirm')
    setSyncDetail(null)
  }

  async function runHeadedSync() {
    if (!syncShop) return
    const shopLabel = syncShop === 'ebay' ? 'eBay' : 'Buyee'
    const source = syncShop
    setImportBusy(true)
    setSyncPhase('waiting_login')
    setSyncDetail(
      `Opening Chrome for ${shopLabel}. If it asks you to sign in, finish login there and leave the window open.`,
    )
    setImportNote(`Opening Chrome for ${shopLabel}…`)
    // Brief beat so “Waiting for login” is readable before the long request.
    await new Promise((resolve) => window.setTimeout(resolve, 600))
    setSyncPhase('reading')
    setSyncDetail(
      `Reading ${shopLabel} orders — can take up to ~10 minutes. Do not close Chrome.`,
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
      const note = String(result.note || 'Sync finished.')
      setSyncPhase('done')
      setSyncDetail(note)
      setImportNote(note)
      setImportRecovery(null)
      setAcqFocus('batch')
      refreshAcquisition()
    } catch (e) {
      const message = e instanceof Error ? e.message : 'Headed sync failed'
      setSyncPhase('error')
      setSyncDetail(message)
      setImportNote(message)
      setImportRecovery(importRecoveryFor(`${source} ${message}`, 'sync'))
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
              Remove from batch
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
        <h1>My records</h1>
        <p className="muted">
          Purchased copies are owned. Bring in shop bills, match Discogs, fill condition, then
          read spend — tallies stay on your tracked artists.
        </p>
      </header>
      <Tabs
        tabs={[...TABS]}
        active={tab}
        onChange={(id) => {
          setTab(id)
          if (id === 'acquisition') setAcqFocus('all')
        }}
      />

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
          <p className="muted small">
            Condition work on copies you already own — grades, obi, insert, sleeve. Ownership and
            bills live under <strong>My records</strong>.
          </p>
          <div className="toolbar" style={{ marginBottom: '0.45rem' }}>
            <button
              type="button"
              className={conditionFocus === 'open' ? 'btn primary' : 'btn'}
              onClick={() => setConditionFocus('open')}
            >
              Still open ({openConditionRows.length})
            </button>
            <button
              type="button"
              className={conditionFocus === 'all' ? 'btn primary' : 'btn'}
              onClick={() => setConditionFocus('all')}
            >
              All copies ({shelfRows.length})
            </button>
            <span className="spacer" />
            <button
              type="button"
              className={conditionView === 'covers' ? 'btn primary' : 'btn'}
              onClick={() => setConditionView('covers')}
            >
              Covers
            </button>
            <button
              type="button"
              className={conditionView === 'table' ? 'btn primary' : 'btn'}
              onClick={() => setConditionView('table')}
            >
              Table
            </button>
          </div>
          {conditionView === 'covers' ? (
            <div className="discogs-cover-pile" role="list">
              {conditionRows.length === 0 ? (
                <p className="muted small">
                  {conditionFocus === 'open'
                    ? 'Condition checklist is filled on every copy here.'
                    : 'No copies on this condition list yet.'}
                </p>
              ) : (
                conditionRows.map((row) => {
                  const id = `${row.marketplace}:${row.listing_id}`
                  const selected =
                    selectedShelf != null &&
                    `${selectedShelf.marketplace}:${selectedShelf.listing_id}` === id
                  const thumb = String(
                    row.listing_image_url || row.image_url || row.discogs_thumb_url || '',
                  ).trim()
                  const title = String(row.title || row.listing_id || 'Copy').trim()
                  const gaps = anatomyGaps(row)
                  const meta = [
                    row.marketplace,
                    row.catalog_number,
                    gaps.length ? `open: ${gaps.slice(0, 2).join(', ')}` : 'filled',
                  ]
                    .map((part) => String(part || '').trim())
                    .filter(Boolean)
                    .join(' · ')
                  return (
                    <button
                      key={id}
                      type="button"
                      role="listitem"
                      className={
                        selected ? 'discogs-cover-card active' : 'discogs-cover-card'
                      }
                      onClick={() => setSelectedShelf(row)}
                    >
                      {thumb ? (
                        <img src={thumb} alt="" referrerPolicy="no-referrer" />
                      ) : (
                        <span className="discogs-cover-empty" aria-hidden />
                      )}
                      <span className="discogs-cover-body">
                        <strong>{title}</strong>
                        <span className="muted small">{meta}</span>
                        {gaps.length ? (
                          <span className="status-badge status-warn">Still open</span>
                        ) : (
                          <span className="status-badge status-ok">Filled</span>
                        )}
                      </span>
                    </button>
                  )
                })
              )}
            </div>
          ) : (
            <div className="review-grid">
              <DataGrid
                rows={conditionRows}
                columns={shelfColumns}
                height={420}
                rowHeight={48}
                onRowClick={(row) => setSelectedShelf(row)}
                getRowId={(row) => `${row.marketplace}:${row.listing_id}`}
                selectedRowId={
                  selectedShelf
                    ? `${selectedShelf.marketplace}:${selectedShelf.listing_id}`
                    : null
                }
              />
            </div>
          )}
          {advanceNote && tab === 'shelf' && (
            <p className="ok small" style={{ marginTop: '0.45rem' }}>
              {advanceNote}
            </p>
          )}
          <CollectionAnatomyEditor
            row={selectedShelf}
            emptyHint="Select a cover (or table row) to fill condition — grades, obi, insert, sleeve."
            onSaved={handleAnatomySaved(shelfRows, setSelectedShelf)}
          />
        </>
      )}

      {tab === 'acquisition' && dataTab === 'acquisition' && data != null && !error && (
        <section className="stack" style={{ gap: '0.85rem' }}>
          {batchResult ? (
            <div className="batch-result-card" role="status">
              <div className="batch-result-head">
                <strong>{batchResult.headline}</strong>
                <button
                  type="button"
                  className="btn"
                  onClick={() => setBatchResult(null)}
                >
                  Dismiss
                </button>
              </div>
              <p className="muted small" style={{ margin: '0.25rem 0 0.55rem' }}>
                {batchResult.note}
              </p>
              <div className="stat-row" style={{ marginBottom: '0.45rem' }}>
                <div className="stat-chip">
                  <span className="muted small">Filled blanks</span>
                  <strong>{batchResult.filled}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">New owned marks</span>
                  <strong>{batchResult.landed + batchResult.owned}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Left in batch</span>
                  <strong>{batchResult.pendingLeft}</strong>
                </div>
                {batchResult.junk > 0 ? (
                  <div className="stat-chip">
                    <span className="muted small">Junk dropped</span>
                    <strong>{batchResult.junk}</strong>
                  </div>
                ) : null}
                <div className="stat-chip">
                  <span className="muted small">Still need Discogs</span>
                  <strong>{needDiscogsPickCount}</strong>
                </div>
              </div>
              <div className="toolbar">
                {needDiscogsPickCount > 0 ? (
                  <button
                    type="button"
                    className="btn primary"
                    onClick={() => {
                      setAcqFocus('discogs')
                      setDiscogsView('covers')
                      const first = allPurchasedRows.find((row) => needsDiscogsPick(row))
                      if (first) setSelectedPurchased(first)
                    }}
                  >
                    Open Need Discogs covers
                  </button>
                ) : null}
                {batchResult.pendingLeft > 0 ? (
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setAcqFocus('batch')}
                  >
                    Review remaining batch
                  </button>
                ) : null}
                <label className="check-inline">
                  <input
                    type="checkbox"
                    checked={autoAdvance}
                    onChange={(e) => setAutoAdvance(e.target.checked)}
                  />
                  Auto-advance after save
                </label>
              </div>
            </div>
          ) : null}
          <div className="acq-step-strip" role="tablist" aria-label="My records steps">
            {ACQ_STEPS.map((step) => {
              const active = acqFocus === step.id
              const count =
                step.id === 'batch'
                  ? pendingRows.length
                  : step.id === 'discogs'
                    ? needDiscogsPickCount
                    : step.id === 'incomplete'
                      ? incompletePurchaseFacts
                      : null
              return (
                <button
                  key={step.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  className={active ? 'acq-step active' : 'acq-step'}
                  title={step.hint}
                  onClick={() => {
                    setAcqFocus(step.id)
                    if (step.id === 'discogs' && needDiscogsPickCount > 0) {
                      const first = allPurchasedRows.find((row) => needsDiscogsPick(row))
                      if (first) setSelectedPurchased(first)
                    }
                  }}
                >
                  <strong>{step.label}</strong>
                  {count != null ? (
                    <span className="muted small">{count}</span>
                  ) : (
                    <span className="muted small">paste / sync</span>
                  )}
                </button>
              )
            })}
            <button
              type="button"
              className={acqFocus === 'all' ? 'acq-step active' : 'acq-step'}
              onClick={() => setAcqFocus('all')}
            >
              <strong>Show all owned</strong>
              <span className="muted small">
                {formatCell(acqStats.purchased_marks ?? allPurchasedRows.length)}
              </span>
            </button>
          </div>

          <div className="stat-row">
            <button
              type="button"
              className="stat-chip stat-chip-btn"
              onClick={() => setAcqFocus('batch')}
              title="Jump to the pending batch"
            >
              <span className="muted small">In batch</span>
              <strong>{formatCell(acqStats.pending ?? pendingRows.length)}</strong>
            </button>
            <button
              type="button"
              className="stat-chip stat-chip-btn"
              onClick={() => setAcqFocus('all')}
              title="Purchased marks are owned copies"
            >
              <span className="muted small">Owned</span>
              <strong>{formatCell(acqStats.purchased_marks ?? allPurchasedRows.length)}</strong>
            </button>
            <button
              type="button"
              className="stat-chip stat-chip-btn"
              onClick={() => setAcqFocus('incomplete')}
              title="Purchase date or price still empty — click to filter"
            >
              <span className="muted small">Missing bill facts</span>
              <strong>{incompletePurchaseFacts}</strong>
            </button>
            <button
              type="button"
              className="stat-chip stat-chip-btn"
              onClick={() => {
                setAcqFocus('discogs')
                const first = allPurchasedRows.find((row) => needsDiscogsPick(row))
                if (first) setSelectedPurchased(first)
              }}
              title="Owned copies with no Discogs match — click to filter"
            >
              <span className="muted small">Need Discogs pick</span>
              <strong>{needDiscogsPickCount}</strong>
            </button>
          </div>

          <div
            className="panel-card"
            id="acq-bring-in"
            style={
              acqFocus === 'batch' || acqFocus === 'discogs' || acqFocus === 'incomplete'
                ? { opacity: 0.72 }
                : undefined
            }
          >
            <h3>Bring in purchases</h3>
            <p className="muted small">
              Paste or upload an order page / CSV / inventory list, or bring in your eBay/Buyee
              purchase history (Chrome opens so you can sign in). This is your bills — not the
              marketplace sales refresh under Keep data fresh. New rows land in the batch below;
              Apply moves them into owned records.
            </p>
            <div className="toolbar" style={{ marginBottom: '0.45rem' }}>
              <button
                type="button"
                className="btn"
                disabled={importBusy || syncPhase === 'waiting_login' || syncPhase === 'reading'}
                onClick={() => beginHeadedSync('ebay')}
              >
                Bring in eBay orders
              </button>
              <button
                type="button"
                className="btn"
                disabled={importBusy || syncPhase === 'waiting_login' || syncPhase === 'reading'}
                onClick={() => beginHeadedSync('buyee')}
              >
                Bring in Buyee orders
              </button>
              <label className="check-inline">
                <input
                  type="checkbox"
                  checked={forceBuyee}
                  onChange={(e) => setForceBuyee(e.target.checked)}
                />
                Re-read Buyee packages already on file (fills empty delivery/cost)
              </label>
            </div>
            {syncPhase !== 'idle' && syncShop ? (
              <div className="sync-progress-card" role="status">
                <div className="batch-result-head">
                  <strong>
                    Bring in {syncShop === 'ebay' ? 'eBay' : 'Buyee'} orders
                  </strong>
                  {(syncPhase === 'confirm' ||
                    syncPhase === 'done' ||
                    syncPhase === 'error') && (
                    <button
                      type="button"
                      className="btn"
                      onClick={() => {
                        setSyncPhase('idle')
                        setSyncShop(null)
                        setSyncDetail(null)
                      }}
                    >
                      {syncPhase === 'confirm' ? 'Cancel' : 'Close'}
                    </button>
                  )}
                </div>
                <ol className="sync-progress-steps">
                  {(
                    [
                      ['confirm', 'Confirm'],
                      ['waiting_login', 'Waiting for login'],
                      ['reading', 'Reading orders'],
                      ['done', 'Done'],
                    ] as const
                  ).map(([id, label]) => {
                    const order = ['confirm', 'waiting_login', 'reading', 'done'] as const
                    const current =
                      syncPhase === 'error'
                        ? order.indexOf('reading')
                        : order.indexOf(
                            syncPhase === 'confirm' ||
                              syncPhase === 'waiting_login' ||
                              syncPhase === 'reading' ||
                              syncPhase === 'done'
                              ? syncPhase
                              : 'confirm',
                          )
                    const stepIndex = order.indexOf(id)
                    const state =
                      syncPhase === 'error' && id === 'reading'
                        ? 'error'
                        : stepIndex < current
                          ? 'done'
                          : stepIndex === current
                            ? 'active'
                            : 'todo'
                    return (
                      <li key={id} className={`sync-progress-step sync-${state}`}>
                        {label}
                      </li>
                    )
                  })}
                </ol>
                {syncDetail ? (
                  <p className="muted small" style={{ margin: '0.35rem 0 0.55rem' }}>
                    {syncDetail}
                  </p>
                ) : (
                  <p className="muted small" style={{ margin: '0.35rem 0 0.55rem' }}>
                    A Chrome window will open. Sign in there if asked, leave it open, then come
                    back here.
                  </p>
                )}
                {syncPhase === 'confirm' ? (
                  <button
                    type="button"
                    className="btn primary"
                    disabled={importBusy}
                    onClick={() => void runHeadedSync()}
                  >
                    Open Chrome and start sync
                  </button>
                ) : null}
                {syncPhase === 'error' ? (
                  <button
                    type="button"
                    className="btn primary"
                    disabled={importBusy}
                    onClick={() => void runHeadedSync()}
                  >
                    Try again
                  </button>
                ) : null}
              </div>
            ) : null}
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
                    setAcqFocus('bring_in')
                    void onPurchaseFiles(files)
                  }}
                  style={{ display: 'none' }}
                />
              </label>
              <span className="muted small">HTML / CSV / text — same as paste</span>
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
                onClick={() => {
                  setAcqFocus('bring_in')
                  void runImport()
                }}
              >
                {importBusy ? 'Working…' : 'Parse into batch'}
              </button>
              <button
                type="button"
                className="btn primary"
                disabled={importBusy || pendingRows.length === 0}
                onClick={() => {
                  setAcqFocus('batch')
                  void landReady()
                }}
                title="Finish the batch: fill blanks on matches, land ready rows, drop junk"
              >
                Apply batch → owned
              </button>
              <button
                type="button"
                className="btn"
                disabled={importBusy || pendingRows.length === 0}
                onClick={() => void clearPending()}
                title="Wipe the batch without making owned records"
              >
                Abandon batch
              </button>
              <details className="acq-advanced">
                <summary className="muted small">Advanced</summary>
                <button
                  type="button"
                  className="btn"
                  disabled={importBusy || pendingRows.length === 0}
                  onClick={() => void classifyPending()}
                >
                  Re-check unmatched in this batch
                </button>
              </details>
              {importNote && <span className="muted small">{importNote}</span>}
            </div>
            {importRecovery ? (
              <div className="import-recovery-card" role="status">
                <div className="batch-result-head">
                  <strong>Try this for {importRecovery.shop}</strong>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => setImportRecovery(null)}
                  >
                    Dismiss
                  </button>
                </div>
                <ol className="import-recovery-steps">
                  {importRecovery.steps.map((step) => (
                    <li key={step}>{step}</li>
                  ))}
                </ol>
              </div>
            ) : (
              <details className="acq-advanced" style={{ marginTop: '0.35rem' }}>
                <summary className="muted small">If paste or upload fails</summary>
                <ul className="import-recovery-steps" style={{ marginTop: '0.35rem' }}>
                  <li>eBay / Buyee: Save the order page as HTML while signed in — not a screenshot.</li>
                  <li>Record City: paste the invoice text including catalog numbers.</li>
                  <li>Inventory lists: text/CSV with catalog or title per line; unpaid re-pastes are skipped on purpose.</li>
                </ul>
              </details>
            )}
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
              <h3>Same catalog — pick which Discogs release ({pickRows.length})</h3>
              <p className="muted small">
                More than one Discogs release shares this catalog number. Choose the right one,
                then use it for this copy.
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
                        aria-label={`Discogs release for ${id}`}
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
                        Use this release
                      </button>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          <div>
            <h3>Batch to check ({pendingRows.length})</h3>
            <p className="muted small" style={{ marginTop: 0 }}>
              Holding bay after sync/paste. When it looks right,{' '}
              <strong>Apply batch → owned</strong>. Row <strong>Remove from batch</strong> drops
              one without ingesting. <strong>Abandon batch</strong> (above) wipes the queue
              without making owned records.
            </p>
            <div className="toolbar" style={{ marginBottom: '0.45rem' }}>
              <button
                type="button"
                className="btn primary"
                disabled={importBusy || pendingRows.length === 0}
                onClick={() => {
                  setAcqFocus('batch')
                  void landReady()
                }}
                title="Finish this batch: fill blanks on matches, land ready rows, drop junk"
              >
                Apply batch → owned
              </button>
              {importNote && tab === 'acquisition' && (
                <span className="muted small">{importNote}</span>
              )}
            </div>
            <DataGrid rows={pendingRows} columns={pendingColumns} height={280} />
          </div>
          <div>
            <h3>
              Owned copies (
              {acqFocus === 'all'
                ? allPurchasedRows.length
                : `${purchasedRows.length} shown · ${allPurchasedRows.length} total`}
              {needDiscogsPickCount
                ? ` · ${needDiscogsPickCount} need Discogs pick`
                : ''}
              {incompletePurchaseFacts
                ? ` · ${incompletePurchaseFacts} missing bill facts`
                : ''}
              )
            </h3>
            {acqFocus === 'discogs' ? (
              <div className="toolbar" style={{ marginTop: 0, marginBottom: '0.45rem' }}>
                <p className="muted small" style={{ margin: 0, flex: 1 }}>
                  <span className="status-badge status-warn">Pick Discogs</span> — tap a cover,
                  then <strong>Use this</strong> in the editor below.
                </p>
                <button
                  type="button"
                  className={discogsView === 'covers' ? 'btn primary' : 'btn'}
                  onClick={() => setDiscogsView('covers')}
                >
                  Covers
                </button>
                <button
                  type="button"
                  className={discogsView === 'table' ? 'btn primary' : 'btn'}
                  onClick={() => setDiscogsView('table')}
                >
                  Table
                </button>
                <button type="button" className="btn" onClick={() => setAcqFocus('all')}>
                  Show all owned
                </button>
              </div>
            ) : null}
            {acqFocus === 'incomplete' ? (
              <p className="muted small" style={{ marginTop: 0 }}>
                Filtered to missing purchase date or price.{' '}
                <button type="button" className="btn" onClick={() => setAcqFocus('all')}>
                  Show all owned
                </button>
              </p>
            ) : null}
            {acqFocus === 'all' && needDiscogsPickCount > 0 ? (
              <p className="muted small" style={{ marginTop: 0 }}>
                Rows tagged <span className="status-badge status-warn">Pick Discogs</span>{' '}
                sort first — or tap step 3 / the Need Discogs count for a cover pile.
              </p>
            ) : null}
            {acqFocus === 'discogs' && discogsView === 'covers' ? (
              <div className="discogs-cover-pile" role="list">
                {purchasedRows.length === 0 ? (
                  <p className="muted small">Nothing left to pick — nice.</p>
                ) : (
                  purchasedRows.map((row) => {
                    const id = `${row.marketplace}:${row.listing_id}`
                    const selected =
                      selectedPurchased != null &&
                      `${selectedPurchased.marketplace}:${selectedPurchased.listing_id}` === id
                    const thumb = String(
                      row.listing_image_url || row.image_url || row.discogs_thumb_url || '',
                    ).trim()
                    const title = String(row.title || row.listing_id || 'Copy').trim()
                    const meta = [
                      row.marketplace,
                      row.catalog_number,
                      row.seller && row.seller !== row.marketplace ? row.seller : '',
                    ]
                      .map((part) => String(part || '').trim())
                      .filter(Boolean)
                      .join(' · ')
                    return (
                      <button
                        key={id}
                        type="button"
                        role="listitem"
                        className={
                          selected ? 'discogs-cover-card active' : 'discogs-cover-card'
                        }
                        onClick={() => setSelectedPurchased(row)}
                      >
                        {thumb ? (
                          <img src={thumb} alt="" referrerPolicy="no-referrer" />
                        ) : (
                          <span className="discogs-cover-empty" aria-hidden />
                        )}
                        <span className="discogs-cover-body">
                          <strong>{title}</strong>
                          <span className="muted small">{meta}</span>
                          <span className="status-badge status-warn">Pick Discogs</span>
                        </span>
                      </button>
                    )
                  })
                )}
              </div>
            ) : (
              <div className="review-grid">
                <DataGrid
                  rows={purchasedRows}
                  columns={purchasedColumns}
                  height={280}
                  rowHeight={48}
                  onRowClick={(row) => setSelectedPurchased(row)}
                  getRowId={(row) => `${row.marketplace}:${row.listing_id}`}
                  selectedRowId={
                    selectedPurchased
                      ? `${selectedPurchased.marketplace}:${selectedPurchased.listing_id}`
                      : null
                  }
                />
              </div>
            )}
            {advanceNote && tab === 'acquisition' && (
              <p className="ok small" style={{ marginTop: '0.45rem' }}>
                {advanceNote}
              </p>
            )}
            <label className="check-inline" style={{ marginTop: '0.35rem' }}>
              <input
                type="checkbox"
                checked={autoAdvance}
                onChange={(e) => setAutoAdvance(e.target.checked)}
              />
              Auto-advance to next open copy after save (off by default)
            </label>
            <CollectionAnatomyEditor
              row={selectedPurchased}
              emptyHint="Select an owned copy to look up Discogs and fill conditions."
              onSaved={(notice) => {
                handleAnatomySaved(allPurchasedRows, setSelectedPurchased)(notice)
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
    {
      field: 'purchase_total_usd',
      headerName: 'Paid all-in',
      width: 110,
      headerTooltip: 'Item + shipping + tax + fees in USD',
    },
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
