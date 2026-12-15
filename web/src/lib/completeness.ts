/** Streamlit Review edition/completeness options and media-aware visibility. */

export const LP_INSERT_OPTIONS = [
  'Automatic / unset',
  'Yes',
  'Missing the insert',
  'Insert only',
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
  'Factory no poster',
] as const

export const TRI_STATE_OPTIONS = ['Automatic / unset', 'Yes', 'No'] as const

export const REGION_OPTIONS = [
  'Automatic / unset',
  'Japan',
  'Hong Kong',
  'Taiwan',
  'USA',
  'UK',
  'Europe',
  'Other',
] as const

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
        'A Japanese LP can have an obi. An LP can have an insert and a poster together. A pressing from outside Japan has no obi. Some copies are insert only or pin-up as the insert — those have no extra poster.',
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
  for (const option of REGION_OPTIONS) {
    if (option === 'Automatic / unset') continue
    if (option.toLowerCase() === folded) return option
  }
  if (folded.includes('japan') || token === '日本' || token === '国内' || folded === 'jp') {
    return 'Japan'
  }
  if (folded.includes('hong kong') || token.includes('香港') || folded === 'hk') return 'Hong Kong'
  if (folded.includes('taiwan') || token.includes('台湾') || token.includes('台灣') || folded === 'tw') {
    return 'Taiwan'
  }
  if (
    folded.includes('united states') ||
    folded === 'us' ||
    folded === 'usa' ||
    folded.includes('america')
  ) {
    return 'USA'
  }
  if (folded.includes('united kingdom') || folded === 'uk' || folded === 'britain' || folded === 'england') {
    return 'UK'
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

/** Map Discogs format / media onto Review media codes. */
export function mediaFromDiscogs(formats: unknown, mediaType?: unknown): string | null {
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
  if (
    [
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
    ].includes(stored)
  ) {
    return stored
  }
  const items = Array.isArray(formats)
    ? formats.map((item) => String(item || '').trim()).filter(Boolean)
    : String(formats || '')
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean)
  if (!items.length) return null
  const folded = items.join(' ').toLowerCase()
  if (folded.includes('cassette')) return 'CASSETTE'
  if (folded.includes('7"') || folded.includes('7”') || folded.includes('7-inch')) return 'EP_7_INCH'
  if (folded.includes('12"') || folded.includes('12”') || folded.includes('12-inch')) {
    return 'SINGLE_12_INCH'
  }
  if (folded.includes('cd') || folded.includes('sacd')) return 'CD'
  if (folded.includes('lp') || folded.includes('vinyl') || folded.includes('album')) return 'LP'
  if (folded.includes('dvd') || folded.includes('blu-ray')) return 'DVD'
  return null
}

export function insertOwnsPoster(insert: string): boolean {
  return ['Pin-up is the insert', 'Insert only', 'Factory no insert'].includes(insert)
}

function notesInsertFact(notes: unknown): string {
  const text = String(notes || '')
  for (const fact of ['Pin-up is the insert.', 'Insert only.', 'Factory no insert.']) {
    if (text.includes(fact)) return fact
  }
  return ''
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
  const current = row.manual_poster_present ?? row.effective_poster_present
  if (isMissing(current)) return 'Automatic / unset'
  if (current === true || current === 'true' || current === 'Yes') return 'Yes'
  const notes = String(row.manual_completeness_notes || '')
  if (notes.includes('Factory no poster')) return 'Factory no poster'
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
  let insertPresent: boolean | null = null
  if (['Yes', 'Insert only', 'Pin-up is the insert'].includes(insert)) insertPresent = true
  else if (['Missing the insert', 'No', 'Factory no insert'].includes(insert)) insertPresent = false

  let posterPresent: boolean | null = null
  if (insertOwnsPoster(insert)) posterPresent = false
  else if (poster === 'Yes') posterPresent = true
  else if (['Missing the poster', 'No', 'Factory no poster'].includes(poster)) posterPresent = false

  let obiValue: boolean | null = null
  if (obi === 'Yes') obiValue = true
  else if (['Missing the obi', 'Factory no obi', 'No'].includes(obi)) obiValue = false
  if (region && region !== 'Automatic / unset' && region !== 'Japan') obiValue = false

  const facts: string[] = []
  if (insert === 'Pin-up is the insert') facts.push('Pin-up is the insert.')
  if (insert === 'Insert only') facts.push('Insert only.')
  if (insert === 'Factory no insert') facts.push('Factory no insert.')
  if (obi === 'Factory no obi') facts.push('Factory no obi.')
  if (obi === 'Missing the obi') facts.push('Missing the obi.')
  if (poster === 'Factory no poster' || insertOwnsPoster(insert)) facts.push('Factory no poster.')
  if (poster === 'Missing the poster') facts.push('Missing the poster.')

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
