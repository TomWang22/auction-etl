import type { ColDef, ValueFormatterParams } from 'ag-grid-community'
import StatusBadge from '../components/StatusBadge'
import ThumbCell from '../components/ThumbCell'
import type { Row } from './api'
import { formatMoney, rowCurrency } from './displayCurrency'
import { formatCell } from './rows'

/** Columns Streamlit Review shows — not the raw warehouse `id` dump. */
const REVIEW_COLUMN_ORDER: { field: string; headerName: string; width?: number; flex?: number }[] = [
  { field: 'image_url', headerName: 'Photo', width: 64 },
  { field: 'title', headerName: 'Title', width: 360, flex: 1.4 },
  { field: 'recent_change_display', headerName: 'Status', width: 72 },
  { field: 'identity_status', headerName: 'Discogs match', width: 130 },
  { field: 'media_type', headerName: 'Media', width: 108 },
  { field: 'artist', headerName: 'Artist', width: 130 },
  { field: 'marketplace', headerName: 'Source', width: 108 },
  { field: 'discogs_thumb_url', headerName: 'Discogs', width: 64 },
  { field: 'seller', headerName: 'Seller', width: 140 },
  { field: 'listing_id', headerName: 'Listing', width: 120 },
  { field: 'auction_format', headerName: 'Sale', width: 100 },
  { field: 'ended_at', headerName: 'Closed', width: 120 },
  { field: 'gross_price', headerName: 'Total', width: 120 },
  { field: 'currency', headerName: 'Cur', width: 64 },
  { field: 'gross_price_usd', headerName: 'Total USD', width: 108 },
  { field: 'final_price', headerName: 'Hammer', width: 110 },
  { field: 'final_price_usd', headerName: 'Hammer USD', width: 110 },
  { field: 'start_price', headerName: 'Start', width: 100 },
  { field: 'start_price_usd', headerName: 'Start USD', width: 100 },
  { field: 'tax_amount', headerName: 'Tax', width: 90 },
  { field: 'tax_usd', headerName: 'Tax USD', width: 90 },
  { field: 'buyout_price_usd', headerName: 'Buyout USD', width: 108 },
  { field: 'bid_count', headerName: 'Bids', width: 72 },
  { field: 'catalog_number', headerName: 'Catalog', width: 110 },
  { field: 'condition_media', headerName: 'Media cond.', width: 100 },
  { field: 'condition_cover', headerName: 'Cover cond.', width: 100 },
  { field: 'opening_at', headerName: 'Opened', width: 120 },
  { field: 'created_at', headerName: 'Added', width: 120 },
  { field: 'auction_url', headerName: 'URL', width: 160 },
]

const MARKETPLACE_LABELS: Record<string, string> = {
  yahoo_auction: 'Yahoo',
  yahoo_fleamarket: 'フリマ',
  ebay: 'eBay',
  gripsweat: 'Gripsweat',
  buyee: 'Buyee',
}

const MEDIA_LABELS: Record<string, string> = {
  LP: 'LP',
  LP_BOX_SET: 'LP box',
  SINGLE_12_INCH: '12″',
  '12_INCH_SINGLE': '12″',
  EP_7_INCH: '7″',
  CD: 'CD',
  CD_BOX_SET: 'CD box',
  CD_SINGLE_8CM: '8cm CD',
  SHM_CD: 'SHM-CD',
  SACD: 'SACD',
  BLU_SPEC_CD: 'Blu-spec',
  CASSETTE: 'Cassette',
  CASSETTE_BOX_SET: 'Cassette box',
  MAGAZINE: 'Magazine',
  MIXED_MEDIA: 'Mixed',
  VINYL: 'Vinyl',
  LP_BULK_LOT: 'LP lot',
  CD_BULK_LOT: 'CD lot',
  EP_BULK_LOT: 'EP lot',
  CASSETTE_BULK_LOT: 'Cassette lot',
  MIXED_BULK_LOT: 'Mixed lot',
  MAGAZINE_BULK_LOT: 'Magazine lot',
  BULK_LOT: 'Bulk lot',
  PRINT: 'Print lot',
  PHOTO: 'Photo lot',
  PHOTOBOOK: 'Photobook lot',
  LASERDISC: 'LaserDisc lot',
  DVD: 'DVD lot',
  VHS: 'VHS lot',
  STAMP: 'Stamp lot',
  SHEET_MUSIC: 'Sheet music lot',
}

function usdMoneyFormatter(params: ValueFormatterParams): string {
  const v = params.value
  if (v === null || v === undefined || v === '') return ''
  const n = typeof v === 'number' ? v : Number(v)
  if (Number.isNaN(n)) return formatCell(v)
  return `$${n.toFixed(2)}`
}

function nativeMoneyFormatter(params: ValueFormatterParams): string {
  const v = params.value
  if (v === null || v === undefined || v === '') return ''
  const n = typeof v === 'number' ? v : Number(v)
  if (Number.isNaN(n)) return formatCell(v)
  const data = (params.data || {}) as Record<string, unknown>
  return formatMoney(n, rowCurrency(data))
}

function marketplaceFormatter(params: ValueFormatterParams): string {
  const raw = String(params.value ?? '')
  return MARKETPLACE_LABELS[raw] || formatCell(params.value)
}

function mediaFormatter(params: ValueFormatterParams): string {
  const raw = String(params.value ?? '').trim()
  if (!raw) return ''
  const upper = raw.toUpperCase().replace(/ /g, '_').replace(/-/g, '_')
  const base = MEDIA_LABELS[raw] || MEDIA_LABELS[upper] || raw.replace(/_/g, ' ')
  if (upper.includes('LOT') || upper.includes('BULK') || upper.includes('MIXED')) {
    return base
  }
  const data = (params.data || {}) as Record<string, unknown>
  const discs = Number(
    data.manual_disc_count ?? data.effective_disc_count ?? data.disc_count ?? 0,
  )
  if (!Number.isFinite(discs) || discs <= 1) return base
  // Discogs / seller style: 2×LP, not bare LP when qty is 2.
  const short =
    upper === 'EP_7_INCH' ? '7″' : upper === 'SINGLE_12_INCH' ? '12″' : base
  return `${discs}×${short}`
}

export function reviewColumnDefs(rows: Row[]): ColDef[] {
  const present = new Set<string>()
  for (const row of rows.slice(0, 50)) {
    for (const key of Object.keys(row)) present.add(key)
  }

  const defs: ColDef[] = []
  for (const col of REVIEW_COLUMN_ORDER) {
    const alwaysShow =
      col.field === 'recent_change_display' || col.field === 'identity_status'
    if (rows.length > 0 && !present.has(col.field) && !alwaysShow) continue
    const isThumb = col.field === 'image_url' || col.field === 'discogs_thumb_url'
    const isUsdMoney = col.field.endsWith('_usd')
    const isNativeMoney = ['gross_price', 'final_price', 'start_price', 'tax_amount'].includes(
      col.field,
    )
    const isGlyph = col.field === 'recent_change_display'
    const isStatus = col.field === 'identity_status'
    const isMarketplace = col.field === 'marketplace'
    const isMedia = col.field === 'media_type'
    defs.push({
      field: col.field,
      headerName: col.headerName,
      width: col.width,
      flex: col.flex,
      sortable: !isThumb,
      filter: !isThumb,
      pinned: ['image_url', 'title', 'recent_change_display'].includes(col.field)
        ? 'left'
        : undefined,
      headerTooltip: isGlyph
        ? '✎ edited collector fields · ✓ processed / matched · blank still open'
        : undefined,
      cellRenderer: isThumb ? ThumbCell : isStatus || isGlyph ? StatusBadge : undefined,
      valueFormatter: isUsdMoney
        ? usdMoneyFormatter
        : isNativeMoney
          ? nativeMoneyFormatter
          : isMarketplace
            ? marketplaceFormatter
            : isMedia
              ? mediaFormatter
              : isThumb || isStatus || isGlyph
                ? undefined
                : (p) => formatCell(p.value),
      tooltipValueGetter: isGlyph
        ? (p) => String(p.data?.recent_change_detail || p.value || '')
        : (p) => formatCell(p.value),
    })
  }
  return defs
}
