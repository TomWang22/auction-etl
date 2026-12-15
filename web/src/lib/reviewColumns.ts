import type { ColDef, ValueFormatterParams } from 'ag-grid-community'
import ThumbCell from '../components/ThumbCell'
import type { Row } from './api'
import { formatCell } from './rows'

/** Columns Streamlit Review shows — not the raw warehouse `id` dump. */
const REVIEW_COLUMN_ORDER: { field: string; headerName: string; width?: number }[] = [
  { field: 'image_url', headerName: 'Photo', width: 72 },
  { field: 'discogs_thumb_url', headerName: 'Discogs', width: 76 },
  { field: 'identity_status', headerName: 'Status', width: 72 },
  { field: 'marketplace', headerName: 'Marketplace', width: 118 },
  { field: 'listing_id', headerName: 'Listing ID', width: 170 },
  { field: 'title', headerName: 'Title', width: 420 },
  { field: 'seller', headerName: 'Seller', width: 170 },
  { field: 'artist', headerName: 'Artist', width: 140 },
  { field: 'auction_format', headerName: 'Sale type', width: 130 },
  { field: 'opening_at', headerName: 'Opened', width: 150 },
  { field: 'ended_at', headerName: 'Closed', width: 150 },
  { field: 'created_at', headerName: 'Added', width: 150 },
  { field: 'start_price_usd', headerName: 'Starting bid USD', width: 130 },
  { field: 'final_price_usd', headerName: 'Hammer USD', width: 120 },
  { field: 'tax_usd', headerName: 'Tax USD', width: 100 },
  { field: 'gross_price_usd', headerName: 'Total USD', width: 120 },
  { field: 'buyout_price_usd', headerName: 'Buyout USD', width: 115 },
  { field: 'bid_count', headerName: 'Bids', width: 80 },
  { field: 'media_type', headerName: 'Media', width: 100 },
  { field: 'catalog_number', headerName: 'Catalog', width: 120 },
  { field: 'condition_media', headerName: 'Media cond.', width: 110 },
  { field: 'condition_cover', headerName: 'Cover cond.', width: 110 },
  { field: 'auction_url', headerName: 'Auction URL', width: 200 },
]

function moneyFormatter(params: ValueFormatterParams): string {
  const v = params.value
  if (v === null || v === undefined || v === '') return ''
  const n = typeof v === 'number' ? v : Number(v)
  if (Number.isNaN(n)) return formatCell(v)
  return `$${n.toFixed(2)}`
}

export function reviewColumnDefs(rows: Row[]): ColDef[] {
  const present = new Set<string>()
  for (const row of rows.slice(0, 50)) {
    for (const key of Object.keys(row)) present.add(key)
  }

  const defs: ColDef[] = []
  for (const col of REVIEW_COLUMN_ORDER) {
    if (rows.length > 0 && !present.has(col.field)) continue
    const isThumb = col.field === 'image_url' || col.field === 'discogs_thumb_url'
    const isMoney = col.field.endsWith('_usd')
    defs.push({
      field: col.field,
      headerName: col.headerName,
      width: col.width,
      sortable: !isThumb,
      filter: !isThumb,
      pinned: ['marketplace', 'listing_id', 'title'].includes(col.field) ? 'left' : undefined,
      cellRenderer: isThumb ? ThumbCell : undefined,
      valueFormatter: isMoney ? moneyFormatter : isThumb ? undefined : (p) => formatCell(p.value),
      tooltipValueGetter: (p) => (isThumb ? formatCell(p.value) : formatCell(p.value)),
    })
  }
  return defs
}
