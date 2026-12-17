import type { Row } from './api'
import { isMatchedIdentity, listingKey, listingKeyFromRow } from './reviewNav'

const UNSET = new Set(['', 'automatic / unset', 'none', 'nan', '<na>', 'nat'])

const NO_POSTER_MEDIA = new Set([
  'CD',
  'CD_BOX_SET',
  'CASSETTE',
  'CASSETTE_BOX_SET',
  'EP_7_INCH',
  'DVD',
  'LASERDISC',
  'MAGAZINE',
  'PHOTO',
])

const BULK_LOT_MEDIA = new Set([
  'LP_BULK_LOT',
  'EP_BULK_LOT',
  'CD_BULK_LOT',
  'CASSETTE_BULK_LOT',
  'MIXED_BULK_LOT',
  'MAGAZINE_BULK_LOT',
  'BULK_LOT',
])

export const PRESSING_TYPE_OPTIONS = [
  'Automatic / unset',
  'STANDARD',
  'FIRST_PRESSING',
  'PROMO_SAMPLE',
  'REISSUE',
] as const

export const VERDICT_OPTIONS = [
  'Automatic / unset',
  'PASS',
  'WATCH',
  'REFERENCE_ONLY',
  'REJECT',
] as const

export const PRESSING_TYPE_LABELS: Record<string, string> = {
  'Automatic / unset': 'Automatic / unset',
  STANDARD: 'Standard',
  FIRST_PRESSING: 'First pressing',
  PROMO_SAMPLE: 'Promo / sample',
  REISSUE: 'Reissue',
}

export const VERDICT_LABELS: Record<string, string> = {
  'Automatic / unset': 'Automatic / unset',
  PASS: 'Pass',
  WATCH: 'Watch',
  REFERENCE_ONLY: 'Reference only',
  REJECT: 'Reject',
}

function isUnset(value: unknown): boolean {
  if (value == null) return true
  if (typeof value === 'boolean') return false
  const text = String(value).trim()
  if (!text) return true
  return UNSET.has(text.toLowerCase())
}

function filledValue(...values: unknown[]): unknown {
  for (const value of values) {
    if (value == null) continue
    if (typeof value === 'boolean') return value
    if (typeof value === 'string' && !value.trim()) continue
    return value
  }
  return null
}

function collectionBulkLot(media: unknown): boolean {
  return BULK_LOT_MEDIA.has(String(media || '').trim().toUpperCase())
}

function mediaAsksDiscCount(media: unknown): boolean {
  return !collectionBulkLot(media)
}

/** Streamlit anatomy_gaps — notes are not a gate. */
export function anatomyGaps(row: Row): string[] {
  const gaps: string[] = []
  const region = String(row.manual_region || row.region || '').trim()
  const media = String(row.manual_media_type || row.media_type || '').trim()

  if (collectionBulkLot(media)) {
    const discs = row.manual_disc_count
    if (discs == null || isUnset(discs)) gaps.push('Lot count')
    else {
      const count = Number(discs)
      if (!Number.isFinite(count) || count <= 0) gaps.push('Lot count')
    }
    if (isUnset(row.manual_condition_media || row.condition_media)) gaps.push('Lot condition')
    if (isUnset(row.manual_verdict || row.verdict)) gaps.push('Verdict')
    return gaps
  }

  if (isUnset(media)) gaps.push('Media type')
  if (isUnset(row.manual_catalog_number || row.catalog_number)) gaps.push('Catalog')
  if (isUnset(region)) gaps.push('Region')
  if (mediaAsksDiscCount(media)) {
    const discs = row.manual_disc_count
    if (discs == null || isUnset(discs)) gaps.push('Disc count')
    else {
      const count = Number(discs)
      if (!Number.isFinite(count) || count <= 0) gaps.push('Disc count')
    }
  }
  if (isUnset(row.manual_pressing_type)) gaps.push('Pressing type')
  if (isUnset(row.manual_condition_media || row.condition_media)) gaps.push('Record')
  if (isUnset(row.manual_condition_cover || row.condition_cover)) gaps.push('Jacket')
  if (isUnset(row.manual_verdict || row.verdict)) gaps.push('Verdict')
  if (region === 'Japan' && isUnset(filledValue(row.manual_obi, row.obi))) gaps.push('Obi')
  if (isUnset(row.manual_insert_present)) gaps.push('Insert')
  const posterMedia = String(row.manual_media_type || row.media_type || '').toUpperCase()
  if (!NO_POSTER_MEDIA.has(posterMedia) && isUnset(row.manual_poster_present)) {
    gaps.push('Poster')
  }
  if (isUnset(row.manual_rental)) gaps.push('Rental')
  if (isUnset(row.manual_sealed)) gaps.push('Sealed')
  return gaps
}

/** Anatomy filled — sale type is optional for the React anatomy editor jump. */
export function shelfAnatomyFilled(row: Row): boolean {
  return anatomyGaps(row).length === 0
}

function openGapCount(row: Row): number {
  return anatomyGaps(row).length
}

/**
 * Nearest other row that is still not filled (Streamlit closest_unfilled_copy).
 * Prefer unmatched identity when distance and gap count tie — same idea as
 * Review jumping to matched/unmatched work that is still open.
 */
export function closestUnfilledCopy(rows: Row[], current: Row): Row | null {
  const currentKey = listingKeyFromRow(current)
  const identities = rows.map(listingKeyFromRow)
  const start = identities.indexOf(currentKey)
  let best: Row | null = null
  let bestDistance = 0
  let bestGaps = 0
  let bestUnmatched = false
  let bestIndex = -1

  for (let index = 0; index < rows.length; index += 1) {
    if (identities[index] === currentKey) continue
    const row = rows[index]
    if (shelfAnatomyFilled(row)) continue

    const distance = start < 0 ? index : Math.abs(index - start)
    const gaps = openGapCount(row)
    const unmatched = !isMatchedIdentity(row.identity_status)
    const nearer = best == null || distance < bestDistance
    const emptier = best != null && distance === bestDistance && gaps > bestGaps
    const preferUnmatched =
      best != null &&
      distance === bestDistance &&
      gaps === bestGaps &&
      unmatched &&
      !bestUnmatched
    const following =
      best != null &&
      distance === bestDistance &&
      gaps === bestGaps &&
      unmatched === bestUnmatched &&
      index > start &&
      bestIndex < start

    if (nearer || emptier || preferUnmatched || following) {
      best = row
      bestDistance = distance
      bestGaps = gaps
      bestUnmatched = unmatched
      bestIndex = index
    }
  }
  return best
}

export function copyLabel(row: Row): string {
  const title = String(row.title || row.album_title || row.catalog_number || row.listing_id || '')
    .trim()
  const market = String(row.marketplace || '').trim()
  if (title && market) return `${title} · ${market}`
  return title || market || listingKeyFromRow(row)
}

export type CollectionSaveNotice = {
  advance?: boolean
  complete?: boolean
  gaps?: string[]
  marketplace?: string
  listingId?: string
  overlay?: Row
  nextLabel?: string
  message?: string
}

export { listingKey, listingKeyFromRow }

/**
 * How hard DataGrid should scroll after selection / rowData sync.
 * - none: nothing selected
 * - if-needed: same listing after a data refresh — only nudge if off-screen
 * - middle: selection id changed (click or complete-Save advance) — bring into view
 */
export function selectionScrollMode(
  previousSelectedId: string | null | undefined,
  nextSelectedId: string | null | undefined,
): 'none' | 'if-needed' | 'middle' {
  const next = nextSelectedId || null
  if (!next) return 'none'
  const prev = previousSelectedId || null
  if (prev === next) return 'if-needed'
  return 'middle'
}
