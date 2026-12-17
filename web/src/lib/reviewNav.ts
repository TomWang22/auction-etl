import type { Row } from './api'

const MATCHED_STATUSES = new Set([
  'filled_auto',
  'filled_manual',
  'matched',
  'confirmed',
])

const MARKETPLACE_LABELS: Record<string, string> = {
  yahoo_auction: 'Yahoo Auctions',
  'yahoo-auctions': 'Yahoo Auctions',
  yahoo: 'Yahoo Auctions',
  yahoo_fleamarket: 'Yahoo フリマ',
  yahoo_frima: 'Yahoo フリマ',
  paypay_fleamarket: 'Yahoo フリマ',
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
}

const LOT_MEDIA = new Set([
  'BULK_LOT',
  'LP_BULK_LOT',
  'CD_BULK_LOT',
  'EP_BULK_LOT',
  'CASSETTE_BULK_LOT',
  'MIXED_BULK_LOT',
  'MAGAZINE_BULK_LOT',
])

export type AdvanceDirection = 'below' | 'above' | null

export type SaveNoticeOpts = {
  advance?: boolean
  markMatched?: boolean
  marketplace?: string
  listingId?: string
  subject?: string
  mediaLabel?: string
  /** When set, used as the full banner text (Discogs fill, errors, etc.). */
  message?: string
}

export function listingKey(
  marketplace: string | null | undefined,
  listingId: string | null | undefined,
): string {
  return `${String(marketplace || '').trim().toLowerCase()}:${String(listingId || '').trim()}`
}

export function listingKeyFromRow(row: Row): string {
  return listingKey(
    row.marketplace != null ? String(row.marketplace) : '',
    row.listing_id != null ? String(row.listing_id) : '',
  )
}

export function parseListingKey(
  key: string,
): { marketplace: string; listingId: string } | null {
  const index = key.indexOf(':')
  if (index <= 0) return null
  const marketplace = key.slice(0, index).trim()
  const listingId = key.slice(index + 1).trim()
  if (!marketplace || !listingId) return null
  return { marketplace, listingId }
}

export function isMatchedIdentity(status: unknown): boolean {
  const key = String(status || '')
    .trim()
    .toLowerCase()
  return MATCHED_STATUSES.has(key)
}

/** Status glyph ✓ means filled / done — same as Streamlit unchecked_review_identities. */
export function isFilledGlyph(row: Row): boolean {
  return String(row.recent_change_display ?? '').trim() === '✓'
}

/** Next open row below this one; the open row above when nothing below is left. */
export function nextOpenListing(
  identities: string[],
  current: string,
  remaining: Set<string> | null,
): string | null {
  const ordered = identities.map(String)
  const index = ordered.indexOf(String(current))
  if (index < 0) return null

  function stillOpen(item: string): boolean {
    if (item === String(current)) return false
    if (remaining == null) return true
    return remaining.has(item)
  }

  for (const item of ordered.slice(index + 1)) {
    if (stillOpen(item)) return item
  }
  for (const item of [...ordered.slice(0, index)].reverse()) {
    if (stillOpen(item)) return item
  }
  return null
}

/**
 * Next-work targets after a save, preferred in this order:
 * 1. blank Status (not edited / not saved yet)
 * 2. unmatched identity
 * 3. Status not ✓ (Streamlit unchecked — includes ✎)
 */
export function openKeysAfterSave(rows: Row[], savedKey: string): Set<string> {
  const blank = new Set<string>()
  const unmatched = new Set<string>()
  const unchecked = new Set<string>()
  for (const row of rows) {
    const key = listingKeyFromRow(row)
    if (!key || key === ':' || key === savedKey) continue
    const glyph = String(row.recent_change_display ?? '').trim()
    if (!glyph) blank.add(key)
    if (!isMatchedIdentity(row.identity_status)) unmatched.add(key)
    if (glyph !== '✓') unchecked.add(key)
  }
  if (blank.size > 0) return blank
  if (unmatched.size > 0) return unmatched
  return unchecked
}

function cleanText(value: unknown): string {
  return String(value ?? '').trim()
}

function shortReviewTitle(text: string, limit = 48): string {
  if (text.length <= limit) return text
  return `${text.slice(0, Math.max(0, limit - 1))}…`
}

function withSeller(label: string, seller: unknown): string {
  const who = cleanText(seller)
  if (!who) return label
  return `${label} · sold by ${who}`
}

export function marketplaceLabel(marketplace: string): string {
  const key = cleanText(marketplace).toLowerCase()
  return MARKETPLACE_LABELS[key] || cleanText(marketplace) || 'Other'
}

export function mediaTypeLabel(mediaType: string): string {
  const key = mediaType.trim()
  if (!key || key === 'Automatic / unset') return 'its format'
  return MEDIA_LABELS[key] || MEDIA_LABELS[key.toUpperCase()] || key
}

function lotFormatUnit(media: string): string {
  const slot = media.toUpperCase()
  if (slot.includes('CASSETTE')) return 'cassette'
  if (slot.includes('MAGAZINE')) return 'magazine'
  if (slot.includes('MIXED')) return 'mixed'
  if (slot.includes('EP') || slot.includes('7')) return 'EP'
  if (slot.includes('CD')) return 'CD'
  if (slot.includes('LP') || slot === 'VINYL') return 'LP'
  return 'piece'
}

/**
 * Mirror Streamlit collector_save_subject:
 * platform + (album/artist) + catalog/matrix · sold by seller.
 * Prefer Discogs/pressing title over the raw marketplace listing line.
 */
export function saveSubject(
  row: Row | null | undefined,
  marketplace: string,
  mediaType?: string,
): string {
  const source = marketplaceLabel(marketplace)
  const seller = row?.seller
  const media = cleanText(mediaType || row?.manual_media_type || row?.media_type)
  const discCount = Number(row?.manual_disc_count ?? row?.disc_count ?? 0)
  const listingId = cleanText(row?.listing_id)
  const isLot = LOT_MEDIA.has(media.toUpperCase()) || Boolean(row?.job_lot || row?.manual_bulk_lot)

  if (isLot) {
    const count = Number.isFinite(discCount) && discCount > 0 ? discCount : 0
    const unit = lotFormatUnit(media)
    if (unit === 'mixed') {
      return withSeller(
        count ? `${source}, ${count}-piece mixed lot` : `${source}, mixed lot`,
        seller,
      )
    }
    if (count) return withSeller(`${source}, ${count} ${unit} lot`, seller)
    return withSeller(`${source}, ${unit} lot`, seller)
  }

  // Matrix / catalog identity — same preference as Streamlit toast.
  const matrix = cleanText(row?.matrix || row?.matrix_number || row?.matrix_display)
  const catalog = cleanText(
    row?.manual_catalog_number || row?.catalog_number || row?.catalog_display || row?.catno,
  )
  const identity = matrix || catalog

  // Discogs/pressing title wins. Fall back to artist (not the raw listing title).
  const album =
    cleanText(row?.album_title) ||
    cleanText(row?.display_title) ||
    cleanText(row?.discogs_title) ||
    cleanText(row?.pressing_title) ||
    cleanText(row?.artist)

  if (identity && album) {
    return withSeller(`${source} (${shortReviewTitle(album)}), ${identity}`, seller)
  }
  if (identity) {
    return withSeller(`${source}, ${identity}`, seller)
  }
  if (album) {
    return withSeller(`${source} (${shortReviewTitle(album, 64)})`, seller)
  }
  if (listingId) {
    return withSeller(`${source}, ${listingId}`, seller)
  }
  return withSeller(source, seller)
}

export function buildSaveNotice(
  opts: SaveNoticeOpts,
  moved: AdvanceDirection,
): string {
  if (opts.message) return opts.message
  const subject = opts.subject || 'listing'
  if (opts.markMatched) {
    const media = opts.mediaLabel || 'its format'
    let notice = `Matched ${subject} under ${media}. Discogs was not required.`
    if (moved === 'below') notice += ' Opened the listing below.'
    else if (moved === 'above') notice += ' Opened the listing above.'
    else notice += ' This pile is clear.'
    return notice
  }
  let notice = `Saved ${subject}.`
  if (moved === 'below') notice += ' Opened the listing below.'
  else if (moved === 'above') notice += ' Opened the listing above.'
  else notice += ' The selected editor was refreshed.'
  return notice
}
