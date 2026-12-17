/** Streamlit Review edition/completeness options and media-aware visibility. */

export const LP_INSERT_OPTIONS = [
  'Automatic / unset',
  'Yes',
  'Missing the insert',
  'Insert only',
  'Missing insert only',
  'Pin-up is the insert',
  'Factory no insert',
] as const

export const LP_OBI_OPTIONS = [
  'Automatic / unset',
  'Yes',
  'Missing the obi',
  'Factory no obi',
] as const

export const LP_POSTER_OPTIONS = [
  'Automatic / unset',
  'Yes',
  'Missing the poster',
  'Poster only',
  'Missing poster only',
  'Pin-up is the poster',
  'Factory no poster',
] as const

export const TRI_STATE_OPTIONS = ['Automatic / unset', 'Yes', 'No'] as const

/** Same region menu as Streamlit Review / My collection. */
export const REGION_OPTIONS = [
  'Automatic / unset',
  'Japan',
  'Hong Kong',
  'Taiwan',
  'Singapore',
  'Malaysia',
  'South Korea',
  'China',
  'United States',
  'United Kingdom',
  'Europe',
  'Other',
] as const

/** Streamlit Review media select options (codes). */
export const MEDIA_TYPE_OPTIONS = [
  'Automatic / unset',
  'LP_BULK_LOT',
  'CD_BULK_LOT',
  'EP_BULK_LOT',
  'CASSETTE_BULK_LOT',
  'MIXED_BULK_LOT',
  'MAGAZINE_BULK_LOT',
  'BULK_LOT',
  'LP',
  'EP_7_INCH',
  'SINGLE_12_INCH',
  'CD',
  'CD_BOX_SET',
  'CASSETTE',
  'DVD',
  'VHS',
  'MAGAZINE',
  'PHOTO',
  'PHOTOBOOK',
  'OTHER',
] as const

export const MEDIA_TYPE_LABELS: Record<string, string> = {
  'Automatic / unset': 'Automatic / unset',
  LP_BULK_LOT: 'LP lot',
  CD_BULK_LOT: 'CD lot',
  EP_BULK_LOT: 'EP lot',
  CASSETTE_BULK_LOT: 'Cassette lot',
  MIXED_BULK_LOT: 'Mixed lot',
  MAGAZINE_BULK_LOT: 'Magazine lot',
  BULK_LOT: 'Bulk lot',
  LP: 'LP',
  EP_7_INCH: 'EP / 7"',
  SINGLE_12_INCH: '12"',
  CD: 'CD',
  CD_BOX_SET: 'CD box set',
  CASSETTE: 'Cassette',
  DVD: 'DVD',
  VHS: 'VHS',
  MAGAZINE: 'Magazine',
  PHOTO: 'Photo',
  PHOTOBOOK: 'Photobook',
  OTHER: 'Other',
}

export type ConditionProfile = {
  kind: string
  scale: 'vinyl' | 'both' | 'letter'
  mediaLabel: string
  coverLabel: string
  help: string
  insertLabel: string
  showObi: boolean
  showPoster: boolean
  posterLabel: string
  caption: string
}

const SHOP_GRADES = ['S', 'A', 'B', 'C', 'D'] as const
const GOLDMINE_GRADES = [
  'M',
  'NM',
  'EX+',
  'EX',
  'EX-',
  'E+',
  'E',
  'E-',
  'VG++',
  'VG+',
  'VG',
  'G+',
  'G',
  'F',
  'P',
] as const

const LETTER_HELP =
  'S through D is the shop scale: S sealed, A clean, B generally good, C a little worn, D heavily worn. Goldmine is M, NM, VG, G, F, and P. Use the scale this seller used.'

export function conditionGradeOptions(scale: ConditionProfile['scale']): string[] {
  if (scale === 'letter') return ['Automatic / unset', ...SHOP_GRADES]
  if (scale === 'both') return ['Automatic / unset', ...SHOP_GRADES, ...GOLDMINE_GRADES]
  return ['Automatic / unset', ...GOLDMINE_GRADES]
}

export function gradesWhenSealed(options: readonly string[]): string[] {
  if (options.includes('S')) return [...options]
  if (options[0] === 'Automatic / unset') {
    return ['Automatic / unset', 'S', ...options.slice(1)]
  }
  return ['S', ...options]
}

/** Shop S (sealed) or Goldmine M (mint) — both mean an unopened copy. */
export const SEALED_GRADES = new Set(['S', 'M'])

export function isSealedGrade(grade: string | null | undefined): boolean {
  return SEALED_GRADES.has(String(grade || '').trim())
}

/**
 * Sealed is allowed only when the media grade is M/S and, when a cover/case
 * grade exists, that grade is also M/S.
 */
export function sealedAllowedForGrades(
  media: string | null | undefined,
  cover: string | null | undefined,
  hasCover: boolean,
): boolean {
  if (!isSealedGrade(media)) return false
  if (!hasCover) return true
  return isSealedGrade(cover)
}

/**
 * M/S on record+sleeve (or disc+case) instantly means Sealed=Yes.
 * Any set non-mint grade means Sealed=No.
 */
export function sealedChoiceForGrades(
  media: string | null | undefined,
  cover: string | null | undefined,
  sealed: string | null | undefined,
  hasCover: boolean,
): string {
  if (sealedAllowedForGrades(media, cover, hasCover)) return 'Yes'
  const mediaSet = Boolean(media && media !== 'Automatic / unset')
  const coverSet = Boolean(hasCover && cover && cover !== 'Automatic / unset')
  if (mediaSet || coverSet) return 'No'
  const choice = String(sealed || '').trim()
  return choice || 'Automatic / unset'
}

/** Pick a grade already on the listing, else Automatic / unset. */
export function autoConditionGrade(
  row: Record<string, unknown> | null | undefined,
  keys: string[],
  options: readonly string[],
): string {
  if (!row) return 'Automatic / unset'
  for (const key of keys) {
    const raw = String(row[key] ?? '').trim()
    if (!raw || raw.toLowerCase() === 'automatic / unset') continue
    if (options.includes(raw)) return raw
    const upper = raw.toUpperCase()
    const hit = options.find((option) => option.toUpperCase() === upper)
    if (hit) return hit
  }
  return 'Automatic / unset'
}

export function conditionProfile(media: string | null | undefined): ConditionProfile {
  const shown = String(media || '').trim().toUpperCase()
  if (shown.includes('LOT') || shown.includes('BULK')) {
    return {
      kind: 'lot',
      scale: 'vinyl',
      mediaLabel: 'Lot condition',
      coverLabel: '',
      help: 'One grade for the whole pile. These records are not one sleeve and one disc.',
      insertLabel: 'Insert',
      showObi: false,
      showPoster: false,
      posterLabel: '',
      caption: 'Several records in one sale. There is no single catalog, obi, or sleeve grade.',
    }
  }
  if (['CD', 'SHM_CD', 'SACD', 'BLU_SPEC_CD', 'CD_SINGLE_8CM', 'CD_BOX_SET'].includes(shown)) {
    return {
      kind: 'cd',
      scale: 'both',
      mediaLabel: 'Disc',
      coverLabel: 'Jewel case',
      help: LETTER_HELP,
      insertLabel: 'Booklet',
      showObi: true,
      showPoster: false,
      posterLabel: '',
      caption:
        'A CD is a disc and a jewel case. The booklet is the insert. Sellers grade it on the shop scale or on Goldmine.',
    }
  }
  if (shown === 'CASSETTE') {
    return {
      kind: 'cassette',
      scale: 'both',
      mediaLabel: 'Tape',
      coverLabel: 'Shell',
      help: LETTER_HELP,
      insertLabel: 'Lyric card',
      showObi: false,
      showPoster: false,
      posterLabel: '',
      caption:
        'A cassette is a tape and a shell. It includes a lyric card, not an obi or a poster. Sellers grade it on the shop scale or on Goldmine.',
    }
  }
  if (shown === 'EP_7_INCH' || shown === 'EP') {
    return {
      kind: 'ep',
      scale: 'vinyl',
      mediaLabel: 'Record',
      coverLabel: 'Sleeve',
      help: '',
      insertLabel: 'Insert',
      showObi: true,
      showPoster: false,
      posterLabel: '',
      caption: 'A 7" is a record and a sleeve. Obi is only on a Japanese pressing.',
    }
  }
  if (['LP', 'VINYL', 'SINGLE_12_INCH', '12_INCH_SINGLE', 'LP_BOX_SET'].includes(shown)) {
    return {
      kind: 'lp',
      scale: 'vinyl',
      mediaLabel: 'Record',
      coverLabel: 'Jacket',
      help: '',
      insertLabel: 'Insert',
      showObi: true,
      showPoster: true,
      posterLabel: 'Poster / pin-up',
      caption:
        'A Japanese LP can have an obi. An LP can have an insert and a poster together. Factory no insert also means factory no poster, unless this pressing is explicitly poster-only / pin-up is the poster. Missing the insert means the pressing included an insert (and may also have a poster). Missing insert only means the pressing was insert-only — no poster — and this copy lacks that sheet, so poster stays out. Poster only / missing poster only mirror that for poster-only packs.',
    }
  }
  return {
    kind: 'other',
    scale: 'vinyl',
    mediaLabel: 'Media condition',
    coverLabel: 'Cover condition',
    help: '',
    insertLabel: 'Insert / lyric sheet',
    showObi: true,
    showPoster: true,
    posterLabel: 'Poster',
    caption: '',
  }
}

export function obiForRegion(region: string | null | undefined): boolean {
  return String(region || '').trim() === 'Japan'
}

/** Map Discogs country/region onto Review region options (Streamlit parity). */
export function regionFromDiscogsCountry(country: unknown): string | null {
  const token = String(country || '').trim()
  if (!token || token.toLowerCase() === 'automatic / unset') return null
  const folded = token.toLowerCase()
  // Legacy React aliases → Streamlit labels.
  if (folded === 'usa') return 'United States'
  if (folded === 'uk') return 'United Kingdom'
  for (const option of REGION_OPTIONS) {
    if (option === 'Automatic / unset') continue
    if (option.toLowerCase() === folded) return option
  }
  if (folded.includes('japan') || token === '日本' || token === '国内' || folded === 'jp') {
    return 'Japan'
  }
  // Discogs often files Polydor Asia as "Singapore, Malaysia & Hong Kong".
  if (folded.includes('hong kong') || token.includes('香港') || folded === 'hk') return 'Hong Kong'
  if (folded.includes('taiwan') || token.includes('台湾') || token.includes('台灣') || folded === 'tw') {
    return 'Taiwan'
  }
  if (folded.includes('singapore') || token.includes('新加坡')) return 'Singapore'
  if (folded.includes('malaysia') || token.includes('马来') || token.includes('馬來')) {
    return 'Malaysia'
  }
  if (folded.includes('korea') || token.includes('韩国') || token.includes('韓國')) {
    return 'South Korea'
  }
  if (folded.includes('china') || token.includes('中国') || token.includes('中國')) return 'China'
  if (
    folded.includes('united states') ||
    folded === 'us' ||
    folded.includes('america')
  ) {
    return 'United States'
  }
  if (
    folded.includes('united kingdom') ||
    folded === 'britain' ||
    folded === 'england'
  ) {
    return 'United Kingdom'
  }
  if (
    folded.includes('europe') ||
    folded.includes('germany') ||
    folded.includes('france') ||
    folded.includes('italy') ||
    folded.includes('netherlands') ||
    folded.includes('spain') ||
    folded.includes('sweden')
  ) {
    return 'Europe'
  }
  return 'Other'
}

/**
 * Prefer a real Discogs country over a stale Other / unset region already on
 * the copy — Use this must fill Hong Kong even when the form said Other.
 */
export function resolveReviewRegion(
  source: {
    manual_region?: unknown
    region?: unknown
    country?: unknown
  },
  fallbackCountry?: unknown,
): string | null {
  const preferred = [
    fallbackCountry,
    source.country,
    source.manual_region,
    source.region,
  ]
  let other: string | null = null
  for (const candidate of preferred) {
    const mapped = regionFromDiscogsCountry(candidate)
    if (!mapped || mapped === 'Automatic / unset') continue
    if (mapped === 'Other') {
      other = other || mapped
      continue
    }
    return mapped
  }
  return other
}

const REVIEW_MEDIA_CODES = new Set([
  'LP',
  'EP_7_INCH',
  'SINGLE_12_INCH',
  'CD',
  'CD_BOX_SET',
  'CASSETTE',
  'DVD',
  'VHS',
  'MAGAZINE',
  'PHOTO',
  'PHOTOBOOK',
  'OTHER',
  'LP_BULK_LOT',
  'CD_BULK_LOT',
  'EP_BULK_LOT',
  'CASSETTE_BULK_LOT',
  'MIXED_BULK_LOT',
  'MAGAZINE_BULK_LOT',
  'BULK_LOT',
])

function formatDetailItems(formats: unknown): string[] {
  if (Array.isArray(formats)) {
    return formats.map((item) => String(item || '').trim()).filter(Boolean)
  }
  return String(formats || '')
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
}

/**
 * Discogs format name + descriptions → Review media code.
 * Gatefold / Trifold are sleeve words — they do not change media type.
 */
function mediaFromFormatBlob(formats: unknown): string | null {
  const items = formatDetailItems(formats)
  if (!items.length) return null
  const folded = items.join(' ').toLowerCase()
  if (folded.includes('cassette') || folded.includes('two-cassette')) return 'CASSETTE'
  if (folded.includes('laserdisc')) return 'DVD'
  if (folded.includes('dvd') || folded.includes('blu-ray') || folded.includes('bluray')) {
    return 'DVD'
  }
  if (folded.includes('file') || folded.includes('mp3') || folded.includes('flac')) {
    return 'OTHER'
  }
  if (folded.includes('flexi')) return 'OTHER'
  // 7" / EP / Single before generic vinyl — Discogs media_type is often Vinyl.
  if (
    (folded.includes('7"') ||
      folded.includes('7”') ||
      folded.includes("7''") ||
      folded.includes('7-inch') ||
      folded.includes('7 inch') ||
      /\b7\s*inch\b/.test(folded) ||
      /\bep\b/.test(folded)) &&
    !folded.includes('lp') &&
    !folded.includes('album') &&
    !folded.includes('12"')
  ) {
    return 'EP_7_INCH'
  }
  if (
    (folded.includes('12"') ||
      folded.includes('12”') ||
      folded.includes("12''") ||
      folded.includes('12-inch') ||
      folded.includes('12 inch') ||
      folded.includes('maxi-single') ||
      /\bmaxi\b/.test(folded)) &&
    !folded.includes('lp') &&
    !folded.includes('album')
  ) {
    return 'SINGLE_12_INCH'
  }
  if (folded.includes('cd') || folded.includes('sacd') || folded.includes('hdcd')) {
    if (folded.includes('box')) return 'CD_BOX_SET'
    return 'CD'
  }
  if (folded.includes('box set') || folded.includes('box-set')) return 'LP'
  if (folded.includes('lp') || folded.includes('album') || folded.includes('mini-album')) {
    return 'LP'
  }
  if (folded.includes('vinyl') || folded.includes('shellac') || folded.includes('lathe')) {
    return 'LP'
  }
  if (folded.includes('10"') || folded.includes('10-inch')) return 'LP'
  return null
}

/** Discogs qty / trifold / 2×LP → disc count. Gatefold alone does not invent 2. */
export function discCountFromDiscogsFormat(
  formats: unknown,
  existing?: unknown,
): number | null {
  if (existing != null && existing !== '') {
    const n = Number(existing)
    if (Number.isFinite(n) && n > 0) return n
  }
  const folded = formatDetailItems(formats).join(' ').toLowerCase()
  if (!folded) return null
  const qty = folded.match(/(?<!\d)(\d{1,2})\s*[x×]/)
  if (qty) {
    const n = Number(qty[1])
    return n > 0 ? n : null
  }
  if (folded.includes('trifold') || folded.includes('tri-fold')) return 3
  if (folded.includes('1lp')) return 1
  if (
    folded.includes('two-cassette') ||
    folded.includes('double lp') ||
    folded.includes('2lp')
  ) {
    return 2
  }
  return null
}

/** Collection-style sleeve readout from Discogs format + disc count. */
export function packageFromDiscogsFormat(row: {
  media_type?: unknown
  manual_media_type?: unknown
  effective_media_type?: unknown
  format_detail?: unknown
  format?: unknown
  disc_count?: unknown
  manual_disc_count?: unknown
  effective_disc_count?: unknown
  format_package?: unknown
}): string {
  const stored = String(row.format_package || '').trim()
  if (stored) return stored
  const media = String(
    row.manual_media_type || row.effective_media_type || row.media_type || '',
  )
    .trim()
    .toUpperCase()
    .replace(/ /g, '_')
    .replace(/-/g, '_')
  const detail = formatDetailItems(row.format_detail || row.format)
    .join(' ')
    .toLowerCase()
  const discs = Number(
    row.manual_disc_count ?? row.effective_disc_count ?? row.disc_count ?? NaN,
  )
  const discN = Number.isFinite(discs) && discs > 0 ? discs : null
  if (media.includes('LOT') || media.includes('BULK')) return 'Bulk lot'
  if (
    media === 'LP_BOX_SET' ||
    media === 'CD_BOX_SET' ||
    media === 'CASSETTE_BOX_SET' ||
    media === 'BOX_SET' ||
    detail.includes('box set')
  ) {
    return 'Box set'
  }
  if (media === 'EP_7_INCH' || media === 'EP') return 'EP'
  if (media === 'CD' || media === 'CD_BOX_SET' || media.includes('CD')) return 'CD'
  if (media.includes('CASSETTE')) return 'Cassette'
  if (media === 'DVD' || media === 'VHS') return 'DVD'
  if (media === 'MAGAZINE') return 'Magazine'
  if (media === 'PHOTOBOOK') return 'Photobook'
  if (media === 'PHOTO' || media === 'PRINT') return 'Photo'
  const vinyl =
    media === 'LP' ||
    media === 'VINYL' ||
    media === 'SINGLE_12_INCH' ||
    media === '12_INCH_SINGLE' ||
    detail.includes('vinyl')
  if (!vinyl) return ''
  const gatefold = detail.includes('gatefold') || detail.includes('gate-fold')
  const trifold = detail.includes('trifold') || detail.includes('tri-fold')
  if (discN != null && discN >= 4) return 'Box set'
  if (discN === 3 || trifold) return 'Trifold'
  // qty=2 alone is Double LP; only say gatefold when Discogs tagged it.
  if (discN === 2) return gatefold ? 'Double LP gatefold' : 'Double LP'
  if (gatefold) return 'Single gatefold'
  if (discN === 1) return 'Single sleeve LP'
  return ''
}

/** Discogs-style 2×LP / 3×CD label when disc count > 1. */
export function mediaLabelWithDiscCount(
  mediaType: unknown,
  discCount?: unknown,
): string {
  const raw = String(mediaType || '').trim()
  if (!raw || raw === 'Automatic / unset') return raw
  const upper = raw.toUpperCase().replace(/ /g, '_').replace(/-/g, '_')
  const base = MEDIA_TYPE_LABELS[upper] || MEDIA_TYPE_LABELS[raw] || raw.replace(/_/g, ' ')
  if (upper.includes('LOT') || upper.includes('BULK') || upper.includes('MIXED')) {
    return base
  }
  const discs = Number(discCount)
  if (!Number.isFinite(discs) || discs <= 1) return base
  const short =
    upper === 'EP_7_INCH' ? '7"' : upper === 'SINGLE_12_INCH' ? '12"' : base
  return `${discs}×${short}`
}

/** Map Discogs format / media onto Review media codes. */
export function mediaFromDiscogs(formats: unknown, mediaType?: unknown): string | null {
  // Format detail wins — Vinyl + 7" must become EP_7_INCH, not LP.
  const fromFormat = mediaFromFormatBlob(formats)
  if (fromFormat) return fromFormat

  const stored = String(mediaType || '')
    .trim()
    .toUpperCase()
    .replace(/ /g, '_')
    .replace(/-/g, '_')
  const aliases: Record<string, string> = {
    SHM_CD: 'CD',
    SACD: 'CD',
    BLU_SPEC_CD: 'CD',
    VINYL: 'LP',
    '7_INCH': 'EP_7_INCH',
    EP: 'EP_7_INCH',
    '12_INCH': 'SINGLE_12_INCH',
    '12_INCH_SINGLE': 'SINGLE_12_INCH',
    LASERDISC: 'DVD',
    LP_BOX_SET: 'LP',
    CASSETTE_BOX_SET: 'CASSETTE',
  }
  if (aliases[stored]) return aliases[stored]
  if (REVIEW_MEDIA_CODES.has(stored)) return stored
  return null
}

/**
 * Streamlit automatic_media_type: listing EP/LP/CD wins over Discogs "Vinyl".
 * Bare Vinyl is not a Review option — refine with format_detail when present.
 */
function normalizeReviewMediaCode(value: unknown, formatDetail?: unknown): string | null {
  const text = String(value || '').trim()
  if (!text || text === 'Automatic / unset') return null
  const upper = text.toUpperCase().replace(/ /g, '_').replace(/-/g, '_')
  if (REVIEW_MEDIA_CODES.has(upper)) return upper
  const fromFormat = mediaFromFormatBlob(formatDetail)
  if (fromFormat) return fromFormat
  if (upper === 'VINYL') return 'LP'
  return mediaFromDiscogs(undefined, text)
}

export function resolveReviewMediaType(row: {
  manual_media_type?: unknown
  effective_media_type?: unknown
  media_type?: unknown
  format_detail?: unknown
  format?: unknown
  title_media_hint?: unknown
}): string {
  const formatDetail = row.format_detail || row.format
  const candidates = [row.manual_media_type, row.media_type, row.effective_media_type]
  for (const candidate of candidates) {
    const normalized = normalizeReviewMediaCode(candidate, formatDetail)
    if (!normalized) continue
    const raw = String(candidate || '').trim()
    const rawUpper = raw.toUpperCase().replace(/ /g, '_').replace(/-/g, '_')
    // Discogs stores media_type as Vinyl — size lives in format_detail.
    if (
      rawUpper === 'VINYL' ||
      (normalized === 'LP' && raw.toLowerCase() === 'vinyl')
    ) {
      const refined = mediaFromFormatBlob(formatDetail)
      if (refined === 'EP_7_INCH' || refined === 'SINGLE_12_INCH') return refined
      if (refined) return refined
      continue
    }
    return normalized
  }
  const fromFormat = mediaFromFormatBlob(formatDetail)
  if (fromFormat) return fromFormat
  // Magazines / photobooks: no catno — backend title classifier fills title_media_hint.
  const hinted = normalizeReviewMediaCode(row.title_media_hint || row.media_type)
  return hinted && REVIEW_MEDIA_CODES.has(hinted) ? hinted : 'Automatic / unset'
}

/** Insert-only packs never included a separate poster. Plain Missing the insert does not. */
export function insertOwnsPoster(insert: string): boolean {
  return ['Pin-up is the insert', 'Insert only', 'Missing insert only'].includes(insert)
}

/** Poster / pin-up is the only factory paper — no separate insert. */
export function posterOwnsInsert(poster: string): boolean {
  return ['Poster only', 'Pin-up is the poster', 'Missing poster only'].includes(poster)
}

/**
 * Factory no insert implies factory no poster, unless the poster control
 * explicitly says this pressing is poster-only / pin-up is the poster.
 */
export function factoryNoInsertImpliesNoPoster(
  insert: string,
  poster: string,
): boolean {
  return insert === 'Factory no insert' && !posterOwnsInsert(poster)
}

/** Lines owned by the insert/poster/obi dropdowns — not free-text notes. */
const PACK_FACT_LINES = [
  'Pin-up is the insert.',
  'Insert only.',
  'Missing insert only.',
  'Factory no insert.',
  'Poster only.',
  'Missing poster only.',
  'Pin-up is the poster.',
  'Factory no poster.',
  'Missing the poster.',
  'Missing the insert.',
  'Factory no obi.',
  'Missing the obi.',
] as const

const PACK_FACT_SET = new Set<string>(PACK_FACT_LINES)

function notesInsertFact(notes: unknown): string {
  const text = String(notes || '')
  for (const line of text.split(/\r?\n/)) {
    const fact = line.trim()
    if (
      fact === 'Pin-up is the insert.' ||
      fact === 'Insert only.' ||
      fact === 'Missing insert only.' ||
      fact === 'Factory no insert.'
    ) {
      return fact
    }
  }
  return ''
}

function notesPosterFact(notes: unknown): string {
  const text = String(notes || '')
  for (const line of text.split(/\r?\n/)) {
    const fact = line.trim()
    if (
      fact === 'Poster only.' ||
      fact === 'Missing poster only.' ||
      fact === 'Pin-up is the poster.' ||
      fact === 'Factory no poster.' ||
      fact === 'Missing the poster.'
    ) {
      return fact
    }
  }
  return ''
}

/** Free-text notes only — dropdowns own the pack fact lines. */
export function notesWithoutPackFacts(notes: unknown): string {
  return String(notes || '')
    .split(/\r?\n/)
    .filter((line) => !PACK_FACT_SET.has(line.trim()))
    .join('\n')
    .trim()
}

/** Keep dropdown pack facts + the user's free-text notes together on save. */
export function mergePackFactsIntoNotes(
  packFacts: string | null | undefined,
  freeText: string,
): string | null {
  const body = notesWithoutPackFacts(freeText)
  const facts = String(packFacts || '')
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => PACK_FACT_SET.has(line))
    .join('\n')
  if (!facts && !body) return null
  if (!facts) return body || null
  if (!body) return facts
  return `${facts}\n${body}`
}

function isMissing(value: unknown): boolean {
  if (value === null || value === undefined) return true
  if (typeof value === 'string' && !value.trim()) return true
  return false
}

export function insertChoiceFromRow(row: Record<string, unknown>): string {
  const fact = notesInsertFact(row.manual_completeness_notes)
  if (fact === 'Pin-up is the insert.') return 'Pin-up is the insert'
  if (fact === 'Insert only.') return 'Insert only'
  if (fact === 'Missing insert only.') return 'Missing insert only'
  if (fact === 'Factory no insert.') return 'Factory no insert'
  const current = row.manual_insert_present ?? row.effective_insert_present
  if (isMissing(current)) return 'Automatic / unset'
  if (current === true || current === 'true' || current === 'Yes') return 'Yes'
  return 'Missing the insert'
}

export function obiChoiceFromRow(row: Record<string, unknown>): string {
  const current = row.manual_obi ?? row.effective_obi
  if (isMissing(current)) return 'Automatic / unset'
  if (current === true || current === 'true' || current === 'Yes') return 'Yes'
  const notes = String(row.manual_completeness_notes || '')
  if (notes.includes('Factory no obi')) return 'Factory no obi'
  return 'Missing the obi'
}

export function posterChoiceFromRow(row: Record<string, unknown>): string {
  const fact = notesPosterFact(row.manual_completeness_notes)
  if (fact === 'Poster only.') return 'Poster only'
  if (fact === 'Missing poster only.') return 'Missing poster only'
  if (fact === 'Pin-up is the poster.') return 'Pin-up is the poster'
  if (fact === 'Factory no poster.') return 'Factory no poster'
  if (fact === 'Missing the poster.') return 'Missing the poster'
  const current = row.manual_poster_present ?? row.effective_poster_present
  if (isMissing(current)) return 'Automatic / unset'
  if (current === true || current === 'true' || current === 'Yes') return 'Yes'
  return 'Missing the poster'
}

export function triChoiceFromRow(
  row: Record<string, unknown>,
  manualKey: string,
  effectiveKey: string,
): string {
  const current = row[manualKey] ?? row[effectiveKey]
  if (isMissing(current)) return 'Automatic / unset'
  if (current === true || current === 'true' || current === 'Yes') return 'Yes'
  return 'No'
}

/** Map UI edition choices into auction_collector write columns. */
export function editionPayload(input: {
  insert: string
  poster: string
  obi: string
  region: string
  rental: string
  sticker: string
  sealed: string
  notes?: string
}): Record<string, unknown> {
  const { insert, poster, obi, region, rental, sticker, sealed } = input
  const posterOnly = posterOwnsInsert(poster)
  const insertOnlyPack = insertOwnsPoster(insert)
  const factoryNoPoster =
    insertOnlyPack ||
    factoryNoInsertImpliesNoPoster(insert, poster) ||
    poster === 'Factory no poster'

  let insertPresent: boolean | null = null
  if (posterOnly) insertPresent = false
  else if (['Yes', 'Insert only', 'Pin-up is the insert'].includes(insert)) insertPresent = true
  else if (
    ['Missing the insert', 'Missing insert only', 'No', 'Factory no insert'].includes(insert)
  ) {
    insertPresent = false
  }

  let posterPresent: boolean | null = null
  if (insertOnlyPack || factoryNoInsertImpliesNoPoster(insert, poster)) posterPresent = false
  else if (poster === 'Yes' || poster === 'Poster only' || poster === 'Pin-up is the poster') {
    posterPresent = true
  } else if (
    ['Missing the poster', 'Missing poster only', 'No', 'Factory no poster'].includes(poster)
  ) {
    posterPresent = false
  }

  let obiValue: boolean | null = null
  if (obi === 'Yes') obiValue = true
  else if (['Missing the obi', 'Factory no obi', 'No'].includes(obi)) obiValue = false
  if (region && region !== 'Automatic / unset' && region !== 'Japan') obiValue = false

  // Pack facts must round-trip: Factory no insert ≠ Missing the insert,
  // Insert only ≠ Missing insert only, and the poster mirrors.
  const facts: string[] = []
  if (posterOnly) {
    facts.push('Factory no insert.')
    if (poster === 'Missing poster only') facts.push('Missing poster only.')
    else if (poster === 'Poster only') facts.push('Poster only.')
    else facts.push('Pin-up is the poster.')
  } else {
    if (insert === 'Pin-up is the insert') facts.push('Pin-up is the insert.')
    else if (insert === 'Insert only') facts.push('Insert only.')
    else if (insert === 'Missing insert only') facts.push('Missing insert only.')
    else if (insert === 'Factory no insert') facts.push('Factory no insert.')
    if (factoryNoPoster) facts.push('Factory no poster.')
    else if (poster === 'Missing the poster') facts.push('Missing the poster.')
  }
  if (obi === 'Factory no obi') facts.push('Factory no obi.')
  if (obi === 'Missing the obi') facts.push('Missing the obi.')

  const tri = (choice: string): boolean | null => {
    if (choice === 'Yes') return true
    if (choice === 'No') return false
    return null
  }

  return {
    manual_insert_present: insertPresent,
    manual_poster_present: posterPresent,
    manual_obi: obiValue,
    manual_region: region === 'Automatic / unset' ? null : region,
    manual_rental: tri(rental),
    manual_sticker: tri(sticker),
    manual_sealed: tri(sealed),
    manual_completeness_notes: facts.length ? facts.join('\n') : null,
  }
}
