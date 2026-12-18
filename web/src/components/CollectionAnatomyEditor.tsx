import { useEffect, useMemo, useRef, useState } from 'react'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import {
  LP_INSERT_OPTIONS,
  LP_OBI_OPTIONS,
  LP_POSTER_OPTIONS,
  MEDIA_TYPE_LABELS,
  MEDIA_TYPE_OPTIONS,
  REGION_OPTIONS,
  TRI_STATE_OPTIONS,
  autoConditionGrade,
  conditionGradeOptions,
  conditionProfile,
  discCountFromDiscogsFormat,
  editionPayload,
  factoryNoInsertImpliesNoPoster,
  gradesWhenSealed,
  insertChoiceFromRow,
  insertOwnsPoster,
  mediaLabelWithDiscCount,
  mergePackFactsIntoNotes,
  notesWithoutPackFacts,
  obiChoiceFromRow,
  obiForRegion,
  packageFromDiscogsFormat,
  posterChoiceFromRow,
  posterOwnsInsert,
  resolveReviewMediaType,
  resolveReviewRegion,
  sealedAllowedForGrades,
  sealedChoiceForGrades,
  triChoiceFromRow,
} from '../lib/completeness'
import {
  PRESSING_TYPE_LABELS,
  PRESSING_TYPE_OPTIONS,
  VERDICT_LABELS,
  VERDICT_OPTIONS,
  anatomyGaps,
  listingKeyFromRow,
  shelfAnatomyFilled,
  type CollectionSaveNotice,
} from '../lib/collectionNav'
import { formatCell } from '../lib/rows'

const BULK_LOT_MEDIA = new Set([
  'LP_BULK_LOT',
  'EP_BULK_LOT',
  'CD_BULK_LOT',
  'CASSETTE_BULK_LOT',
  'MIXED_BULK_LOT',
  'MAGAZINE_BULK_LOT',
  'BULK_LOT',
])

function isBulkLotMedia(media: string): boolean {
  return BULK_LOT_MEDIA.has(String(media || '').trim().toUpperCase())
}

function identityLabel(status: unknown): string {
  const raw = String(status || '').trim()
  if (!raw) return 'Pick Discogs'
  const folded = raw.toLowerCase()
  if (folded === 'unmatched' || folded === 'unknown' || folded === 'new') {
    return 'Pick Discogs'
  }
  if (
    folded === 'needs_review' ||
    folded === 'need_decision' ||
    folded === 'review' ||
    folded === 'ambiguous'
  ) {
    return 'Confirm Discogs'
  }
  if (folded === 'filled_auto') return 'Matched'
  if (
    folded === 'filled_manual' ||
    folded === 'matched' ||
    folded === 'confirmed'
  ) {
    return 'Matched'
  }
  return raw.replace(/_/g, ' ')
}

function identityTone(label: string): string {
  switch (label) {
    case 'Matched':
      return 'ok'
    case 'Confirm Discogs':
    case 'Pick Discogs':
      return 'warn'
    default:
      return 'muted'
  }
}

type Props = {
  row: Row | null
  onSaved?: (notice?: CollectionSaveNotice) => void
  emptyHint?: string
}

function SelectField({
  label,
  value,
  options,
  onChange,
  disabled,
  help,
  formatLabel,
}: {
  label: string
  value: string
  options: readonly string[]
  onChange: (next: string) => void
  disabled?: boolean
  help?: string
  formatLabel?: (option: string) => string
}) {
  return (
    <label className="field" title={help}>
      <span>{label}</span>
      <select value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        {options.map((option) => (
          <option key={option} value={option}>
            {formatLabel ? formatLabel(option) : option}
          </option>
        ))}
      </select>
    </label>
  )
}

function TextField({
  label,
  value,
  onChange,
  type = 'text',
  help,
}: {
  label: string
  value: string
  onChange: (next: string) => void
  type?: string
  help?: string
}) {
  return (
    <label className="field" title={help}>
      <span>{label}</span>
      <input type={type} value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  )
}

function hitThumb(hit: Row): string {
  return String(hit.thumb || hit.discogs_thumb_url || '')
}

function hitId(hit: Row): number | null {
  const raw = hit.id ?? hit.discogs_id ?? hit.release_id
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? n : null
}

function moneyCell(value: unknown, currency?: unknown): string {
  if (value == null || value === '') return '—'
  const amount = Number(value)
  if (!Number.isFinite(amount)) return formatCell(value)
  const code = String(currency || '').trim().toUpperCase()
  if (code === 'JPY') return `¥${Math.round(amount).toLocaleString()}`
  if (code === 'USD' || !code) {
    return `$${amount.toLocaleString(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`
  }
  return `${amount.toLocaleString()} ${code}`
}

export default function CollectionAnatomyEditor({
  row,
  onSaved,
  emptyHint = 'Select a shelf or purchased row to fill conditions, Discogs, and pack completeness.',
}: Props) {
  const [detail, setDetail] = useState<Row | null>(null)
  const [mediaType, setMediaType] = useState('Automatic / unset')
  const [catalogNumber, setCatalogNumber] = useState('')
  const [region, setRegion] = useState('Automatic / unset')
  const [discCount, setDiscCount] = useState('')
  const [pressingType, setPressingType] = useState('Automatic / unset')
  const [conditionMedia, setConditionMedia] = useState('Automatic / unset')
  const [conditionCover, setConditionCover] = useState('Automatic / unset')
  const [verdict, setVerdict] = useState('Automatic / unset')
  const [obi, setObi] = useState('Automatic / unset')
  const [insert, setInsert] = useState('Automatic / unset')
  const [poster, setPoster] = useState('Automatic / unset')
  const [rental, setRental] = useState('Automatic / unset')
  const [sticker, setSticker] = useState('Automatic / unset')
  const [sealed, setSealed] = useState('Automatic / unset')
  const [completenessNotes, setCompletenessNotes] = useState('')
  const [collectorNotes, setCollectorNotes] = useState('')
  const [paidAmount, setPaidAmount] = useState('')
  const [paidCurrency, setPaidCurrency] = useState('USD')
  const [paidOn, setPaidOn] = useState('')
  const [deliveredOn, setDeliveredOn] = useState('')
  const [purchaseNotes, setPurchaseNotes] = useState('')
  const [pressingQuery, setPressingQuery] = useState('')
  const [hits, setHits] = useState<Row[]>([])
  const [searching, setSearching] = useState(false)
  const [applying, setApplying] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const boundListingKeyRef = useRef<string | null>(null)

  useEffect(() => {
    if (!row) {
      boundListingKeyRef.current = null
      setDetail(null)
      return
    }
    const marketplace = String(row.marketplace || '').trim()
    const listingId = String(row.listing_id || '').trim()
    const listingIdentity = marketplace && listingId ? listingKeyFromRow(row) : null
    // Same listing with a new row object (stay-path rebind) must keep status and edits.
    if (listingIdentity && listingIdentity === boundListingKeyRef.current) return
    boundListingKeyRef.current = listingIdentity
    const record = row as Record<string, unknown>
    setDetail(row)
    const resolvedMedia = resolveReviewMediaType(row)
    setMediaType(resolvedMedia)
    setCatalogNumber(
      String(
        row.manual_catalog_number ||
          row.effective_catalog_number ||
          row.catalog_number ||
          '',
      ),
    )
    const regionValue =
      resolveReviewRegion({
        manual_region: row.manual_region || row.effective_region,
        region: row.region,
        country: row.country,
      }) || 'Automatic / unset'
    setRegion(regionValue)
    const discRaw =
      row.manual_disc_count ?? row.effective_disc_count ?? row.disc_count ?? null
    setDiscCount(discRaw != null && discRaw !== '' ? String(discRaw) : '')
    const press = String(row.manual_pressing_type || '').trim()
    setPressingType(
      PRESSING_TYPE_OPTIONS.includes(press as (typeof PRESSING_TYPE_OPTIONS)[number])
        ? press
        : 'Automatic / unset',
    )
    const mediaForGrades = resolvedMedia === 'Automatic / unset' ? '' : resolvedMedia
    const gradeOptions = conditionGradeOptions(conditionProfile(mediaForGrades).scale)
    setConditionMedia(
      autoConditionGrade(
        row,
        [
          'manual_condition_media',
          'effective_condition_media',
          'condition_media',
          'media_condition',
        ],
        gradeOptions,
      ),
    )
    setConditionCover(
      autoConditionGrade(
        row,
        [
          'manual_condition_cover',
          'effective_condition_cover',
          'condition_cover',
          'cover_condition',
        ],
        gradeOptions,
      ),
    )
    const verdictValue = String(row.manual_verdict || row.verdict || '').trim()
    setVerdict(
      VERDICT_OPTIONS.includes(verdictValue as (typeof VERDICT_OPTIONS)[number])
        ? verdictValue
        : 'Automatic / unset',
    )
    setObi(obiChoiceFromRow(record))
    setInsert(insertChoiceFromRow(record))
    setPoster(posterChoiceFromRow(record))
    setRental(triChoiceFromRow(record, 'manual_rental', 'effective_rental'))
    setSticker(triChoiceFromRow(record, 'manual_sticker', 'effective_sticker'))
    setSealed(triChoiceFromRow(record, 'manual_sealed', 'effective_sealed'))
    setCompletenessNotes(notesWithoutPackFacts(row.manual_completeness_notes))
    setCollectorNotes(String(row.manual_collector_notes || ''))
    const paidRaw = row.manual_purchase_price ?? row.paid_amount
    setPaidAmount(paidRaw != null && paidRaw !== '' ? String(paidRaw) : '')
    setPaidCurrency(
      String(row.manual_purchase_currency || row.paid_currency || 'USD')
        .trim()
        .toUpperCase() || 'USD',
    )
    setPaidOn(String(row.manual_purchase_date || row.paid_on || '').slice(0, 10))
    setDeliveredOn(
      String(row.manual_delivered_on || row.delivered_on || '').slice(0, 10),
    )
    setPurchaseNotes(
      String(row.manual_purchase_notes || row.billing_note || ''),
    )
    setPressingQuery(
      String(row.manual_catalog_number || row.catalog_number || '').trim(),
    )
    setHits([])
    setStatus(null)
    setError(null)
  }, [row])

  const lotMode = isBulkLotMedia(mediaType)
  const profile = useMemo(() => conditionProfile(mediaType), [mediaType])
  const showObi = !lotMode && profile.showObi && obiForRegion(region)
  const showPoster =
    !lotMode &&
    (profile.showPoster ||
      (profile.kind === 'ep' &&
        (poster === 'Yes' ||
          poster === 'Missing the poster' ||
          posterOwnsInsert(poster))))
  const insertLocked = posterOwnsInsert(poster)
  const effectiveInsert = insertLocked ? 'Factory no insert' : insert
  const posterLocked = insertOwnsPoster(effectiveInsert)
  const forceFactoryNoPoster =
    posterLocked || factoryNoInsertImpliesNoPoster(effectiveInsert, poster)
  const listingDiscCount = Number(
    discCount || detail?.manual_disc_count || detail?.effective_disc_count || detail?.disc_count || 0,
  )
  const wantsMultiDisc =
    (Number.isFinite(listingDiscCount) && listingDiscCount >= 2) ||
    /\b2\s*lp\b|2枚組|3枚組|2\s*[x×]/i.test(String(detail?.title || ''))
  const hasCoverGrade = Boolean(profile.coverLabel) && profile.kind !== 'lot'
  const canSeal =
    profile.kind !== 'lot' &&
    sealedAllowedForGrades(conditionMedia, conditionCover, hasCoverGrade)
  const copyIsSealed = sealed === 'Yes' && profile.kind !== 'lot'
  const gradeOptions = useMemo(() => {
    const base = conditionGradeOptions(profile.scale)
    return copyIsSealed ? gradesWhenSealed(base) : base
  }, [profile.scale, copyIsSealed])

  useEffect(() => {
    if (forceFactoryNoPoster && poster !== 'Factory no poster') {
      setPoster('Factory no poster')
    }
  }, [forceFactoryNoPoster, poster])

  useEffect(() => {
    if (insertLocked && insert !== 'Factory no insert') {
      setInsert('Factory no insert')
    }
  }, [insertLocked, insert])

  useEffect(() => {
    if (rental === 'Yes') setSticker('Yes')
    if (rental === 'No') setSticker('No')
  }, [rental])

  useEffect(() => {
    if (profile.kind === 'lot') return
    setSealed((current) =>
      sealedChoiceForGrades(conditionMedia, conditionCover, current, hasCoverGrade),
    )
  }, [conditionMedia, conditionCover, hasCoverGrade, profile.kind])

  useEffect(() => {
    if (!copyIsSealed) return
    setConditionMedia('S')
    if (profile.coverLabel) setConditionCover('S')
  }, [copyIsSealed, profile.coverLabel])

  if (!row || !detail) {
    return <p className="muted small">{emptyHint}</p>
  }

  const marketplace = String(detail.marketplace || '')
  const listingId = String(detail.listing_id || '')
  const listingImage = String(detail.image_url || detail.listing_image_url || '')
  const discogsThumb = String(detail.discogs_thumb_url || '')
  const sellerDescription = String(
    detail.seller_report_text || detail.description || detail.manual_purchase_notes || '',
  ).trim()
  const observedCondition = String(detail.condition_text || '').trim()
  const observedFromDescription = [String(detail.title || '').trim(), sellerDescription]
    .filter(Boolean)
    .join('\n')
    .trim()
  const formatText = String(detail.format_detail || detail.format || '').trim()
  const packageLabel = packageFromDiscogsFormat({
    ...detail,
    media_type: mediaType || detail.media_type,
    format_detail: detail.format_detail || detail.format,
    disc_count: discCount || detail.disc_count,
    manual_disc_count: discCount || detail.manual_disc_count,
    format_package: detail.format_package,
  })
  const displayCurrency = String(
    detail.paid_currency || detail.manual_purchase_currency || detail.bill_currency || 'USD',
  )
  const itemAmount =
    detail.paid_amount ?? detail.manual_purchase_price ?? detail.item_amount ?? null
  const shipDisplay =
    detail.shipping_usd != null && detail.shipping_usd !== ''
      ? moneyCell(detail.shipping_usd, 'USD')
      : moneyCell(detail.shipping_amount, displayCurrency)
  const taxDisplay =
    detail.tax_usd != null && detail.tax_usd !== ''
      ? moneyCell(detail.tax_usd, 'USD')
      : moneyCell(detail.tax_amount, displayCurrency)
  const feesDisplay =
    detail.fees_usd != null && detail.fees_usd !== ''
      ? moneyCell(detail.fees_usd, 'USD')
      : moneyCell(detail.fee_amount, displayCurrency)
  const costChips: Array<[string, string]> = [
    ['Item', moneyCell(itemAmount, displayCurrency)],
    ['Ship', shipDisplay],
    ['Tax', taxDisplay],
    ['Fees', feesDisplay],
    ['Paid all-in', moneyCell(detail.landed_usd ?? detail.purchase_total_usd, 'USD')],
  ]
  const matchedLabel = (() => {
    const label = identityLabel(detail.identity_status)
    const hasPressing =
      detail.pressing_id != null && String(detail.pressing_id).trim() !== ''
    // A filled_manual status without a pressing is still a pick for the user.
    if (!hasPressing && label === 'Matched') return 'Pick Discogs'
    if (!hasPressing && !String(detail.identity_status || '').trim()) {
      return 'Pick Discogs'
    }
    return label
  })()
  const needsDiscogsPick =
    matchedLabel === 'Pick Discogs' || matchedLabel === 'Confirm Discogs'

  function collectorBody(): Row {
    const edition = editionPayload({
      insert: lotMode ? 'Automatic / unset' : insertLocked ? 'Factory no insert' : insert,
      poster: lotMode
        ? 'Automatic / unset'
        : forceFactoryNoPoster
          ? 'Factory no poster'
          : poster,
      obi: showObi ? obi : 'No',
      region: lotMode ? 'Automatic / unset' : region,
      rental: lotMode ? 'Automatic / unset' : rental,
      sticker: lotMode ? 'Automatic / unset' : sticker,
      sealed: lotMode ? 'Automatic / unset' : sealed,
    })
    const gradeOrNull = (value: string) =>
      !value || value === 'Automatic / unset' ? null : value
    const paidTrimmed = paidAmount.trim()
    return {
      ...edition,
      manual_media_type: mediaType === 'Automatic / unset' ? null : mediaType || null,
      manual_catalog_number: lotMode ? null : catalogNumber.trim() || null,
      manual_region: lotMode
        ? null
        : region === 'Automatic / unset'
          ? null
          : region,
      manual_disc_count: discCount === '' ? null : Number(discCount),
      manual_pressing_type: lotMode
        ? null
        : pressingType === 'Automatic / unset'
          ? null
          : pressingType,
      manual_condition_media: gradeOrNull(conditionMedia),
      manual_condition_cover: lotMode ? null : gradeOrNull(conditionCover),
      manual_verdict: verdict === 'Automatic / unset' ? null : verdict,
      manual_rental: lotMode ? null : edition.manual_rental,
      manual_sticker: lotMode ? null : edition.manual_sticker,
      manual_completeness_notes: mergePackFactsIntoNotes(
        String(edition.manual_completeness_notes || ''),
        completenessNotes,
      ),
      manual_collector_notes: collectorNotes.trim() || null,
      manual_purchase_price: paidTrimmed === '' ? null : Number(paidTrimmed),
      manual_purchase_currency: paidCurrency.trim().toUpperCase() || 'USD',
      manual_purchase_date: paidOn.trim() || null,
      manual_delivered_on: deliveredOn.trim() || null,
      manual_purchase_notes: purchaseNotes.trim() || null,
    }
  }

  const liveGaps = anatomyGaps({
    ...detail,
    ...collectorBody(),
  })
  const anatomyComplete = liveGaps.length === 0

  function paintFromDiscogs(source: Row, fallbackCountry?: unknown) {
    const catalog = String(
      source.catno || source.catalog_number || source.manual_catalog_number || '',
    ).trim()
    if (catalog) setCatalogNumber(catalog)

    const media = resolveReviewMediaType({
      manual_media_type: source.manual_media_type,
      media_type: source.media_type,
      effective_media_type: source.effective_media_type,
      format_detail: source.format_detail || source.format,
      format: source.format,
      title_media_hint: source.title_media_hint,
    })
    if (media && media !== 'Automatic / unset') setMediaType(media)

    const nextRegion = resolveReviewRegion(source, fallbackCountry)
    if (nextRegion) setRegion(nextRegion)

    const inferredDiscs = discCountFromDiscogsFormat(
      source.format_detail || source.format,
      source.disc_count ?? source.manual_disc_count ?? source.effective_disc_count,
    )
    if (inferredDiscs != null) {
      setDiscCount(String(inferredDiscs))
    } else if (source.disc_count != null && source.disc_count !== '') {
      setDiscCount(String(source.disc_count))
    }

    setDetail((prev) => {
      const base = { ...(prev || {}) }
      if (catalog) {
        base.catalog_number = catalog
        base.manual_catalog_number = catalog
      }
      if (media) {
        base.media_type = media
        base.manual_media_type = media
      }
      if (nextRegion) {
        base.region = nextRegion
        base.manual_region = nextRegion
        base.country = source.country || fallbackCountry || base.country
      }
      const thumb = String(source.thumb || source.discogs_thumb_url || '')
      if (thumb) base.discogs_thumb_url = thumb
      if (source.identity_status) base.identity_status = source.identity_status
      if (source.pressing_id != null) base.pressing_id = source.pressing_id
      return base
    })
  }

  async function save() {
    if (!marketplace || !listingId) {
      setError('Missing marketplace / listing id.')
      return
    }
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      const body = collectorBody()
      const result = await fetchJson<Row>('/api/collection/shelf/anatomy', {
        method: 'PATCH',
        body: JSON.stringify({
          marketplace,
          listing_id: listingId,
          ...body,
        }),
      })
      const overlay: Row = { ...(detail || {}), ...body }
      setDetail(overlay)
      const gaps = anatomyGaps(overlay)
      const complete = shelfAnatomyFilled(overlay)
      if (complete) {
        setStatus('Saved. This copy is filled.')
      } else if (gaps.length) {
        setStatus(`Saved. Still needs: ${gaps.join(', ')}.`)
      } else {
        setStatus(String(result.note || 'Saved collector record.'))
      }
      onSaved?.({
        advance: complete,
        complete,
        gaps,
        marketplace,
        listingId,
        overlay,
        message: complete
          ? 'Saved. This copy is filled.'
          : gaps.length
            ? `Saved. Still needs: ${gaps.join(', ')}.`
            : String(result.note || 'Saved.'),
      })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Save failed')
    } finally {
      setBusy(false)
    }
  }

  async function lookupPressing() {
    const q = pressingQuery.trim()
    if (q.length < 2) return
    setSearching(true)
    setError(null)
    try {
      const payload = await fetchJson<{ rows: Row[] }>('/api/match/discogs/search', {
        method: 'POST',
        body: JSON.stringify({
          query: q,
          artist: detail?.artist_name || detail?.artist || null,
          title: detail?.album_title || detail?.title || null,
          media_type: mediaType || detail?.media_type || null,
        }),
      })
      setHits(payload.rows || [])
      if (!(payload.rows || []).length) {
        setStatus('Discogs has nothing under that year, album, or catalog.')
      } else {
        setStatus(null)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Discogs search failed')
    } finally {
      setSearching(false)
    }
  }

  async function useRelease(releaseId: number, hit?: Row) {
    if (!marketplace || !listingId) return
    setApplying(releaseId)
    setError(null)
    setStatus(null)
    if (hit) paintFromDiscogs(hit)
    try {
      const payload = await fetchJson<{ applied?: Row; listing?: Row }>(
        '/api/collection/shelf/discogs/apply',
        {
          method: 'POST',
          body: JSON.stringify({
            marketplace,
            listing_id: listingId,
            release_id: releaseId,
          }),
        },
      )
      const applied = payload.applied || {}
      const listing = payload.listing || {}
      const nextRegion =
        resolveReviewRegion(applied, hit?.country) ||
        resolveReviewRegion(listing, hit?.country) ||
        resolveReviewRegion({ country: hit?.country })
      const formatBlob =
        hit?.format ||
        hit?.format_detail ||
        applied.format_detail ||
        applied.format ||
        listing.format_detail ||
        listing.format
      const merged: Row = {
        ...(detail || {}),
        ...listing,
        ...applied,
        catalog_number:
          applied.catalog_number || listing.catalog_number || listing.manual_catalog_number,
        manual_catalog_number:
          applied.catalog_number || listing.manual_catalog_number || listing.catalog_number,
        format: formatBlob,
        format_detail: formatBlob,
        media_type: applied.media_type || listing.media_type || listing.manual_media_type,
        manual_media_type: applied.media_type || listing.manual_media_type || listing.media_type,
        region: nextRegion || applied.region || listing.region || listing.manual_region,
        manual_region:
          nextRegion || listing.manual_region || applied.region || listing.region,
        country: applied.country || listing.country || hit?.country,
        discogs_thumb_url:
          applied.discogs_thumb_url ||
          listing.discogs_thumb_url ||
          hitThumb(hit || {}) ||
          detail?.discogs_thumb_url,
        identity_status: applied.identity_status || listing.identity_status || 'filled_manual',
        pressing_id: applied.pressing_id ?? listing.pressing_id,
      }
      paintFromDiscogs(merged, hit?.country)
      if (nextRegion) setRegion(nextRegion)
      setDetail(merged)
      setHits([])
      setStatus('Matched from Discogs. Confirm condition below, then Save.')
      onSaved?.({
        marketplace,
        listingId,
        overlay: merged,
        message: 'Matched from Discogs. Confirm condition below, then Save.',
      })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not apply Discogs release')
    } finally {
      setApplying(null)
    }
  }

  function importDescriptionIntoNotes() {
    if (!sellerDescription) return
    setCollectorNotes((current) => {
      const existing = current.trim()
      if (!existing) return sellerDescription
      if (existing.includes(sellerDescription)) return existing
      return `${existing}\n\n— Seller / purchase notes —\n${sellerDescription}`
    })
    setStatus('Imported notes into collector notes.')
  }

  const titleHint =
    formatCell(detail.title) ||
    formatCell(detail.catalog_number) ||
    mediaLabelWithDiscCount(detail.media_type, detail.disc_count)

  return (
    <section className="bottom-editor collection-anatomy" aria-label="Collection copy editor">
      <div className="detail-head">
        <div>
          <div className="muted small">
            {marketplace} · {listingId}
            {detail.seller ? ` · ${formatCell(detail.seller)}` : ''}
          </div>
          <strong>{titleHint || 'Selected copy'}</strong>
        </div>
        <div className="actions">
          {detail.auction_url ? (
            <a className="btn" href={String(detail.auction_url)} target="_blank" rel="noreferrer">
              Open listing ↗
            </a>
          ) : null}
          <button className="btn primary" type="button" disabled={busy} onClick={() => void save()}>
            {busy ? 'Saving…' : 'Save this copy'}
          </button>
          {status && <span className="ok">{status}</span>}
        </div>
      </div>

      {error && <p className="error">{error}</p>}

      {needsDiscogsPick ? (
        <p className="status-badge status-warn" style={{ alignSelf: 'flex-start' }}>
          {matchedLabel === 'Confirm Discogs'
            ? 'Confirm Discogs — pick the right release below, then Use this.'
            : 'Pick Discogs — search below for this copy, then Use this.'}
        </p>
      ) : null}

      <div className="stat-row compact">
        {costChips.map(([label, value]) => (
          <div className="stat-chip" key={label}>
            <span className="muted small">{label}</span>
            <strong>{value}</strong>
          </div>
        ))}
        <div className="stat-chip">
          <span className="muted small">Discogs match</span>
          <strong title={String(detail.identity_status || 'unmatched')}>
            <span className={`status-badge status-${identityTone(matchedLabel)}`}>
              {matchedLabel}
            </span>
          </strong>
        </div>
        <div className="stat-chip">
          <span className="muted small">Condition</span>
          <strong
            title={
              anatomyComplete
                ? 'Condition checklist filled — same gate as Review ✓'
                : `Still open: ${liveGaps.join(', ')}`
            }
          >
            {anatomyComplete ? (
              <span className="status-glyph" aria-label="Complete">
                ✓
              </span>
            ) : (
              <span className="status-badge status-warn">Still open</span>
            )}
          </strong>
        </div>
      </div>

      <h3>Purchase facts</h3>
      <p className="muted small">
        Fill missing Paid / dates on logged inventory copies — same fields Sync
        fills from eBay and Buyee bills.
      </p>
      <div className="form form-4">
        <TextField label="Paid" value={paidAmount} onChange={setPaidAmount} type="number" />
        <label className="field">
          <span>Currency</span>
          <select value={paidCurrency} onChange={(e) => setPaidCurrency(e.target.value)}>
            {['USD', 'JPY', 'HKD', 'TWD', 'EUR', 'GBP'].map((code) => (
              <option key={code} value={code}>
                {code}
              </option>
            ))}
          </select>
        </label>
        <TextField label="Acquired" value={paidOn} onChange={setPaidOn} type="date" />
        <TextField
          label="Delivered"
          value={deliveredOn}
          onChange={setDeliveredOn}
          type="date"
        />
      </div>
      <label className="field">
        <span>Purchase / billing notes</span>
        <textarea
          value={purchaseNotes}
          onChange={(e) => setPurchaseNotes(e.target.value)}
          rows={3}
          placeholder="Shipping, tax, fees, lot notes…"
        />
      </label>

      <h3>Photos</h3>
      <div className="photo-pair">
        <div className="photo-card">
          {listingImage ? (
            <img src={listingImage} alt="Listing" referrerPolicy="no-referrer" />
          ) : (
            <span className="muted small">No listing photo stored.</span>
          )}
          <span className="muted small">Listing</span>
        </div>
        <div className="photo-card">
          {discogsThumb ? (
            <img src={discogsThumb} alt="Discogs" referrerPolicy="no-referrer" />
          ) : (
            <span className="muted small">No Discogs cover yet.</span>
          )}
          <span className="muted small">Discogs</span>
        </div>
      </div>

      {!lotMode ? (
        <>
          <h3>{needsDiscogsPick ? 'Pick Discogs release' : 'Look up on Discogs'}</h3>
          <p className="muted small">
            {needsDiscogsPick
              ? 'Required for this copy. Type a year, album name, catalog number (MR 3037), or Discogs release id, pick the cover, then Use this.'
              : 'Type a year, an album name, a catalog number (MR 3037 or 2475536), or a Discogs release id from the URL. Pick the cover, then Use this — same as Review marketplace sales. Discogs match flips to Matched once applied.'}
          </p>
          <div className="toolbar">
            <input
              value={pressingQuery}
              onChange={(e) => setPressingQuery(e.target.value)}
              placeholder="1972, MR 3037, 2475536, or 6165448"
              aria-label="Discogs year album catalog or release id"
              style={{ minWidth: 280 }}
            />
            <button
              className="btn primary"
              type="button"
              disabled={searching || pressingQuery.trim().length < 2}
              onClick={() => void lookupPressing()}
            >
              {searching ? 'Searching…' : 'Look up'}
            </button>
          </div>

          {wantsMultiDisc && (
            <p className="muted small">
              This listing looks like a{' '}
              {listingDiscCount >= 2 ? `${listingDiscCount}×` : 'multi-disc '}
              set. Prefer a Discogs catno that covers every disc.
            </p>
          )}
          {hits.length > 0 && (
            <div className="discogs-hits">
              {hits.map((hit, index) => {
                const id = hitId(hit)
                const thumb = hitThumb(hit)
                const formats = Array.isArray(hit.format)
                  ? hit.format.join(', ')
                  : formatCell(hit.format)
                const multiHint = hit.covers_multi_disc ? ' · covers multi-disc' : ''
                return (
                  <div
                    className={`discogs-hit${hit.covers_multi_disc ? ' discogs-hit-preferred' : ''}`}
                    key={`${id || 'hit'}-${index}`}
                  >
                    {thumb ? (
                      <img src={thumb} alt="" referrerPolicy="no-referrer" />
                    ) : (
                      <div className="discogs-hit-empty" />
                    )}
                    <div className="discogs-hit-body">
                      <strong>{formatCell(hit.title)}</strong>
                      <span className="muted small">
                        {[hit.catno, hit.year, hit.country, formats]
                          .filter(Boolean)
                          .join(' · ')}
                        {multiHint}
                      </span>
                    </div>
                    <button
                      className="btn primary"
                      type="button"
                      disabled={!id || applying === id}
                      onClick={() => id && void useRelease(id, hit)}
                    >
                      {applying === id ? '…' : 'Use this'}
                    </button>
                  </div>
                )
              })}
            </div>
          )}
        </>
      ) : (
        <p className="muted small">
          Bulk lot: Discogs identity stays off. Count the copies in the pile, give one grade, and
          save — same as Streamlit My collection.
        </p>
      )}

      <h3>Pressing identification</h3>
      <div className="form form-4">
        <SelectField
          label="Media type"
          value={
            MEDIA_TYPE_OPTIONS.includes(mediaType as (typeof MEDIA_TYPE_OPTIONS)[number])
              ? mediaType
              : 'Automatic / unset'
          }
          options={MEDIA_TYPE_OPTIONS}
          onChange={setMediaType}
          formatLabel={(option) => {
            const base = MEDIA_TYPE_LABELS[option] || option
            if (option === mediaType) {
              return mediaLabelWithDiscCount(option, discCount) || base
            }
            return base
          }}
        />
        {lotMode ? (
          <TextField
            label="Copies in the lot"
            value={discCount}
            onChange={setDiscCount}
            type="number"
            help="How many records / discs are in this one package (2+)."
          />
        ) : (
          <>
            <TextField
              label="Catalog / matrix number"
              value={catalogNumber}
              onChange={setCatalogNumber}
              help="Optional for magazines, photos, and photobooks — classify from the title."
            />
            <SelectField
              label="Region"
              value={
                REGION_OPTIONS.includes(region as (typeof REGION_OPTIONS)[number])
                  ? region
                  : 'Other'
              }
              options={REGION_OPTIONS}
              onChange={setRegion}
            />
            <TextField
              label="Disc count"
              value={discCount}
              onChange={setDiscCount}
              type="number"
              help="1 is a single sleeve. 2 is a double LP / gatefold. 3 is a trifold. 4 or 5 is a box set."
            />
            <SelectField
              label="Pressing type"
              value={
                PRESSING_TYPE_OPTIONS.includes(
                  pressingType as (typeof PRESSING_TYPE_OPTIONS)[number],
                )
                  ? pressingType
                  : 'Automatic / unset'
              }
              options={PRESSING_TYPE_OPTIONS}
              onChange={setPressingType}
              formatLabel={(option) => PRESSING_TYPE_LABELS[option] || option}
            />
          </>
        )}
      </div>
      {(packageLabel || formatText) && (
        <p className="muted small">
          {packageLabel ? `Package: ${packageLabel}` : null}
          {packageLabel && formatText ? ' · ' : null}
          {formatText ? `Discogs format: ${formatText}` : null}
        </p>
      )}

      <h3>Condition and assessment</h3>
      {profile.caption && <p className="muted small">{profile.caption}</p>}
      {copyIsSealed && !lotMode && (
        <p className="muted small">
          A sealed copy is S on the {profile.mediaLabel.toLowerCase()}
          {profile.coverLabel ? ` and the ${profile.coverLabel.toLowerCase()}` : ''}.
        </p>
      )}
      <div className="form form-4">
        <SelectField
          label={lotMode ? 'Lot condition' : profile.mediaLabel}
          value={gradeOptions.includes(conditionMedia) ? conditionMedia : 'Automatic / unset'}
          options={gradeOptions}
          onChange={setConditionMedia}
          disabled={copyIsSealed}
        />
        {!lotMode && profile.coverLabel ? (
          <SelectField
            label={profile.coverLabel}
            value={gradeOptions.includes(conditionCover) ? conditionCover : 'Automatic / unset'}
            options={gradeOptions}
            onChange={setConditionCover}
            disabled={copyIsSealed}
          />
        ) : null}
        <SelectField
          label="Verdict"
          value={
            VERDICT_OPTIONS.includes(verdict as (typeof VERDICT_OPTIONS)[number])
              ? verdict
              : 'Automatic / unset'
          }
          options={VERDICT_OPTIONS}
          onChange={setVerdict}
          formatLabel={(option) => VERDICT_LABELS[option] || option}
        />
      </div>

      {!lotMode && (
        <>
          <h3>Edition and completeness</h3>
          <div className="form form-4">
            {showObi && (
              <SelectField label="Obi" value={obi} options={LP_OBI_OPTIONS} onChange={setObi} />
            )}
            <SelectField
              label={profile.insertLabel}
              value={insertLocked ? 'Factory no insert' : insert}
              options={LP_INSERT_OPTIONS}
              onChange={setInsert}
              disabled={insertLocked}
            />
            {showPoster && (
              <SelectField
                label={profile.posterLabel || 'Poster / pin-up'}
                value={forceFactoryNoPoster ? 'Factory no poster' : poster}
                options={LP_POSTER_OPTIONS}
                onChange={setPoster}
                disabled={posterLocked}
              />
            )}
            <SelectField
              label="Rental"
              value={rental}
              options={TRI_STATE_OPTIONS}
              onChange={setRental}
            />
            <SelectField
              label="Rental sticker"
              value={sticker}
              options={TRI_STATE_OPTIONS}
              onChange={setSticker}
              disabled={rental === 'Yes' || rental === 'No'}
            />
            <SelectField
              label="Sealed"
              value={sealed}
              options={TRI_STATE_OPTIONS}
              onChange={setSealed}
              disabled={!canSeal}
            />
          </div>
        </>
      )}

      <h3>Notes</h3>
      <label className="field">
        <span>Observed condition</span>
        <input
          type="text"
          value={
            observedCondition &&
            !['used', 'pre-owned', 'preowned'].includes(observedCondition.toLowerCase())
              ? observedCondition
              : observedFromDescription
                ? observedFromDescription.slice(0, 180)
                : 'Not available'
          }
          disabled
          readOnly
        />
      </label>
      <label className="field">
        <span>Condition / pressing notes</span>
        <textarea
          value={completenessNotes}
          onChange={(e) => setCompletenessNotes(e.target.value)}
          rows={4}
          placeholder="Pressing quirks, missing parts, matrix notes…"
        />
      </label>
      <label className="field">
        <span>Collector notes</span>
        <textarea
          value={collectorNotes}
          onChange={(e) => setCollectorNotes(e.target.value)}
          rows={5}
          placeholder="Your notes on this copy…"
        />
      </label>
      <div className="notes-description">
        <div className="toolbar" style={{ marginBottom: '0.4rem' }}>
          <strong className="small">Purchase / seller notes</strong>
          <button
            className="btn"
            type="button"
            disabled={!sellerDescription}
            title="Copy purchase notes into Collector notes"
            onClick={importDescriptionIntoNotes}
          >
            Import into collector notes
          </button>
        </div>
        {sellerDescription ? (
          <pre className="seller-description">{sellerDescription}</pre>
        ) : (
          <p className="muted small">No seller description stored for this listing yet.</p>
        )}
      </div>
    </section>
  )
}
