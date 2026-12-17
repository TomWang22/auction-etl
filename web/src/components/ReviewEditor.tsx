import { useEffect, useMemo, useState } from 'react'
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
  editionPayload,
  factoryNoInsertImpliesNoPoster,
  gradesWhenSealed,
  insertChoiceFromRow,
  discCountFromDiscogsFormat,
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
  amountInDisplayCurrency,
  formatMoney,
  nativeAmount,
  readDisplayCurrency,
  rowCurrency,
  writeDisplayCurrency,
  type DisplayCurrency,
} from '../lib/displayCurrency'
import { isMatchedIdentity, mediaTypeLabel, saveSubject } from '../lib/reviewNav'
import type { SaveNoticeOpts } from '../lib/reviewNav'
import { formatCell } from '../lib/rows'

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

export default function ReviewEditor({
  marketplace,
  listingId,
  onSaved,
  onClose,
}: {
  marketplace: string
  listingId: string
  onSaved: (opts?: SaveNoticeOpts) => void
  onClose: () => void
}) {
  const url = `/api/review/listings/${encodeURIComponent(marketplace)}/${encodeURIComponent(listingId)}`
  const [detail, setDetail] = useState<Row | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const [mediaType, setMediaType] = useState('')
  const [catalogNumber, setCatalogNumber] = useState('')
  const [region, setRegion] = useState('Automatic / unset')
  const [discCount, setDiscCount] = useState('')
  const [conditionMedia, setConditionMedia] = useState('')
  const [conditionCover, setConditionCover] = useState('')
  const [obi, setObi] = useState('Automatic / unset')
  const [insert, setInsert] = useState('Automatic / unset')
  const [poster, setPoster] = useState('Automatic / unset')
  const [rental, setRental] = useState('Automatic / unset')
  const [sticker, setSticker] = useState('Automatic / unset')
  const [sealed, setSealed] = useState('Automatic / unset')
  const [completenessNotes, setCompletenessNotes] = useState('')
  const [collectorNotes, setCollectorNotes] = useState('')

  const [pressingQuery, setPressingQuery] = useState('')
  const [hits, setHits] = useState<Row[]>([])
  const [searching, setSearching] = useState(false)
  const [applying, setApplying] = useState<number | null>(null)
  const [displayCurrency, setDisplayCurrency] = useState<DisplayCurrency>(() =>
    readDisplayCurrency('USD'),
  )

  useEffect(() => {
    let cancelled = false
    setDetail(null)
    setError(null)
    setStatus(null)
    setHits([])
    setPressingQuery('')
    fetchJson<Row>(url)
      .then((row) => {
        if (cancelled) return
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
        setObi(obiChoiceFromRow(row))
        setInsert(insertChoiceFromRow(row))
        setPoster(posterChoiceFromRow(row))
        setRental(triChoiceFromRow(row, 'manual_rental', 'effective_rental'))
        setSticker(triChoiceFromRow(row, 'manual_sticker', 'effective_sticker'))
        setSealed(triChoiceFromRow(row, 'manual_sealed', 'effective_sealed'))
        setCompletenessNotes(notesWithoutPackFacts(row.manual_completeness_notes))
        setCollectorNotes(String(row.manual_collector_notes || ''))
        const shortlist = row.discogs_shortlist
        if (Array.isArray(shortlist)) setHits(shortlist as Row[])
      })
      .catch((e: Error) => !cancelled && setError(e.message))
    return () => {
      cancelled = true
    }
  }, [url])

  const profile = useMemo(() => conditionProfile(mediaType), [mediaType])
  const showObi = profile.showObi && obiForRegion(region)
  const showPoster =
    profile.showPoster ||
    (profile.kind === 'ep' &&
      (poster === 'Yes' ||
        poster === 'Missing the poster' ||
        posterOwnsInsert(poster)))
  const insertLocked = posterOwnsInsert(poster)
  const effectiveInsert = insertLocked ? 'Factory no insert' : insert
  // Insert-only packs disable the poster control. Factory no insert also
  // forces factory no poster unless poster is explicitly poster-only /
  // pin-up is the poster — leave the control enabled so that override works.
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

  useEffect(() => {
    if (!detail) return
    setConditionMedia((current) =>
      current && current !== 'Automatic / unset'
        ? current
        : autoConditionGrade(
            detail,
            [
              'manual_condition_media',
              'effective_condition_media',
              'condition_media',
              'media_condition',
            ],
            gradeOptions,
          ),
    )
    if (profile.coverLabel) {
      setConditionCover((current) =>
        current && current !== 'Automatic / unset'
          ? current
          : autoConditionGrade(
              detail,
              [
                'manual_condition_cover',
                'effective_condition_cover',
                'condition_cover',
                'cover_condition',
              ],
              gradeOptions,
            ),
      )
    }
  }, [detail, gradeOptions, profile.coverLabel])

  function collectorBody(): Row {
    const edition = editionPayload({
      insert: insertLocked ? 'Factory no insert' : insert,
      poster: forceFactoryNoPoster ? 'Factory no poster' : poster,
      obi: showObi ? obi : 'No',
      region,
      rental,
      sticker,
      sealed,
    })
    const gradeOrNull = (value: string) =>
      !value || value === 'Automatic / unset' ? null : value
    return {
      ...edition,
      manual_media_type: mediaType || null,
      manual_catalog_number: catalogNumber || null,
      manual_disc_count: discCount === '' ? null : Number(discCount),
      manual_condition_media: gradeOrNull(conditionMedia),
      manual_condition_cover: gradeOrNull(conditionCover),
      manual_completeness_notes: mergePackFactsIntoNotes(
        String(edition.manual_completeness_notes || ''),
        completenessNotes,
      ),
      manual_collector_notes: collectorNotes.trim() || null,
    }
  }

  function subjectRow(overrides?: Row): Row {
    return {
      ...(detail || {}),
      ...overrides,
      marketplace,
      listing_id: listingId,
      // Form values win for the toast — same as Streamlit reading the widgets.
      manual_catalog_number: catalogNumber || detail?.manual_catalog_number,
      catalog_number: catalogNumber || detail?.catalog_number,
      manual_media_type: mediaType || detail?.manual_media_type,
      media_type: mediaType || detail?.media_type,
      manual_disc_count: discCount === '' ? detail?.manual_disc_count : Number(discCount),
      seller: detail?.seller,
      artist: detail?.artist,
      album_title:
        detail?.album_title ||
        detail?.display_title ||
        detail?.discogs_title ||
        detail?.pressing_title ||
        null,
      matrix: detail?.matrix || detail?.matrix_number || detail?.matrix_display || null,
    }
  }

  function noticeBase(extra?: Partial<SaveNoticeOpts>, rowOverrides?: Row): SaveNoticeOpts {
    return {
      marketplace,
      listingId,
      subject: saveSubject(subjectRow(rowOverrides), marketplace, mediaType),
      mediaLabel: mediaTypeLabel(mediaType),
      ...extra,
    }
  }

  async function save() {
    if (!detail) return
    setSaving(true)
    setError(null)
    setStatus(null)
    try {
      const body = collectorBody()
      const updated = await fetchJson<Row>(url, { method: 'PATCH', body: JSON.stringify(body) })
      setDetail(updated && typeof updated === 'object' ? { ...detail, ...updated } : { ...detail, ...body })
      onSaved(noticeBase({ advance: true }))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  async function markMatched() {
    if (!detail) return
    setSaving(true)
    setError(null)
    setStatus(null)
    try {
      const body = collectorBody()
      const updated = await fetchJson<Row>(`${url}/mark-matched`, {
        method: 'POST',
        body: JSON.stringify(body),
      })
      setDetail(
        updated && typeof updated === 'object'
          ? { ...detail, ...updated, identity_status: updated.identity_status || 'filled_manual' }
          : { ...detail, ...body, identity_status: 'filled_manual' },
      )
      onSaved(noticeBase({ advance: true, markMatched: true }))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  async function lookupPressing() {
    const q = pressingQuery.trim()
    if (q.length < 2) return
    setSearching(true)
    setError(null)
    try {
      const payload = await fetchJson<{ rows: Row[] }>(`${url}/discogs/search`, {
        method: 'POST',
        body: JSON.stringify({
          query: q,
          artist: detail?.artist || null,
          title: detail?.title || null,
          media_type: mediaType || detail?.media_type || null,
        }),
      })
      setHits(payload.rows || [])
      if (!(payload.rows || []).length) setStatus('Discogs has nothing under that year, album, or catalog.')
      else setStatus(null)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setSearching(false)
    }
  }

  function paintFromDiscogs(source: Row, fallbackCountry?: unknown) {
    const catalog = String(source.catno || source.catalog_number || source.manual_catalog_number || '').trim()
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

  async function useRelease(releaseId: number, hit?: Row) {
    setApplying(releaseId)
    setError(null)
    setStatus(null)
    const hitCountry = hit?.country
    // Streamlit paints the card into the form immediately so Use this never
    // looks like a no-op while Discogs/warehouse writes finish.
    if (hit) paintFromDiscogs(hit)
    try {
      const payload = await fetchJson<{ listing?: Row; applied?: Row }>(`${url}/discogs/apply`, {
        method: 'POST',
        body: JSON.stringify({ release_id: releaseId }),
      })
      const applied = payload.applied || {}
      const listing = payload.listing || {}
      const nextRegion =
        resolveReviewRegion(applied, hitCountry) ||
        resolveReviewRegion(listing, hitCountry) ||
        resolveReviewRegion({ country: hitCountry })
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
        catalog_number: applied.catalog_number || listing.catalog_number || listing.manual_catalog_number,
        manual_catalog_number:
          applied.catalog_number || listing.manual_catalog_number || listing.catalog_number,
        format: formatBlob,
        format_detail: formatBlob,
        media_type: applied.media_type || listing.media_type || listing.manual_media_type,
        manual_media_type: applied.media_type || listing.manual_media_type || listing.media_type,
        region: nextRegion || applied.region || listing.region || listing.manual_region,
        manual_region: nextRegion || applied.region || listing.manual_region || listing.region,
        country: applied.country || listing.country || hitCountry,
        discogs_thumb_url: applied.discogs_thumb_url || listing.discogs_thumb_url,
        identity_status: applied.identity_status || listing.identity_status || 'filled_manual',
        pressing_id: applied.pressing_id ?? listing.pressing_id,
      }
      paintFromDiscogs(merged, hitCountry)
      setDetail(merged)
      setHits([])
      setStatus('Matched from Discogs. Confirm condition below, then Save.')
      onSaved(
        noticeBase(
          {
            advance: false,
            message: `Filled ${saveSubject(
              subjectRow({
                ...merged,
                album_title:
                  merged.album_title ||
                  merged.display_title ||
                  merged.discogs_title ||
                  merged.title ||
                  detail?.album_title,
              }),
              marketplace,
              String(merged.manual_media_type || mediaType),
            )} from Discogs.`,
          },
          merged,
        ),
      )
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setApplying(null)
    }
  }

  const listingImage = String(detail?.image_url || detail?.listing_image_url || '')
  const discogsThumb = String(detail?.discogs_thumb_url || '')
  const alreadyMatched = isMatchedIdentity(detail?.identity_status)
  const lotMode = profile.kind === 'lot'
  const canMarkMatched = Boolean(detail) && !alreadyMatched && !lotMode
  const sellerDescription = String(detail?.seller_report_text || detail?.description || '').trim()
  const observedCondition = String(detail?.condition_text || '').trim()
  const observedFromDescription = [String(detail?.title || '').trim(), sellerDescription]
    .filter(Boolean)
    .join('\n')
    .trim()
  const formatText = String(detail?.format_detail || detail?.format || '').trim()
  const packageLabel = packageFromDiscogsFormat({
    ...(detail || {}),
    media_type: mediaType || detail?.media_type,
    format_detail: detail?.format_detail || detail?.format,
    disc_count: discCount || detail?.disc_count,
    manual_disc_count: discCount || detail?.manual_disc_count,
    format_package: detail?.format_package,
  })

  function importDescriptionIntoNotes() {
    if (!sellerDescription) return
    setCollectorNotes((current) => {
      const existing = current.trim()
      if (!existing) return sellerDescription
      if (existing.includes(sellerDescription)) return existing
      return `${existing}\n\n— Seller description —\n${sellerDescription}`
    })
    setStatus('Imported seller description into collector notes.')
  }

  return (
    <section className="bottom-editor" aria-label="Listing editor">
      <div className="detail-head">
        <div>
          <div className="muted small">
            {marketplace} · {listingId}
            {detail?.seller ? ` · ${formatCell(detail.seller)}` : ''}
          </div>
          <strong>{detail ? formatCell(detail.title) || 'Selected listing' : 'Loading listing…'}</strong>
        </div>
        <div className="actions">
          {detail?.auction_url ? (
            <a className="btn" href={String(detail.auction_url)} target="_blank" rel="noreferrer">
              Open listing ↗
            </a>
          ) : null}
          <button className="btn primary" disabled={saving || !detail} onClick={() => void save()}>
            {saving ? 'Saving…' : 'Save collector record'}
          </button>
          <button
            className="btn"
            type="button"
            disabled={saving || !canMarkMatched}
            title="Save this form and file the sale under the media type chosen here. Discogs does not have to list the release."
            onClick={() => void markMatched()}
          >
            Mark matched
          </button>
          <button className="btn" onClick={onClose}>
            Close
          </button>
          {status && <span className="ok">{status}</span>}
        </div>
      </div>

      {error && <p className="error">{error}</p>}
      {!detail && !error && <p className="muted">Loading…</p>}

      {detail && (
        <>
          <div className="toolbar" style={{ marginBottom: '0.35rem' }}>
            <span className="muted small">Display currency</span>
            <div className="pill-row" role="group" aria-label="Display currency">
              {(['USD', 'JPY'] as DisplayCurrency[]).map((code) => (
                <button
                  key={code}
                  type="button"
                  className={displayCurrency === code ? 'pill active' : 'pill'}
                  aria-pressed={displayCurrency === code}
                  onClick={() => {
                    setDisplayCurrency(code)
                    writeDisplayCurrency(code)
                  }}
                >
                  {code}
                </button>
              ))}
            </div>
          </div>
          <div className="stat-row compact">
            {(
              [
                ['Starting', 'start'],
                ['Sale', 'sale'],
                ['Tax', 'tax'],
                ['Total', 'total'],
              ] as const
            ).map(([label, kind]) => {
              const native = nativeAmount(detail, kind)
              const nativeCode = rowCurrency(detail)
              const converted = amountInDisplayCurrency(detail, kind, displayCurrency)
              const sameAsNative =
                converted != null &&
                native != null &&
                nativeCode === displayCurrency &&
                Math.abs(converted - native) < 0.005
              return (
                <div className="stat-chip" key={label}>
                  <span className="muted small">{label}</span>
                  <strong>{formatMoney(native, nativeCode)}</strong>
                  {!sameAsNative && converted != null ? (
                    <span className="muted small">
                      ≈ {formatMoney(converted, displayCurrency)}
                    </span>
                  ) : null}
                </div>
              )
            })}
            <div className="stat-chip">
              <span className="muted small">Bids</span>
              <strong>{formatCell(detail.bid_count)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Identity</span>
              <strong title={String(detail.identity_status || 'unmatched')}>
                <span
                  className={`status-badge status-${
                    alreadyMatched
                      ? 'ok'
                      : ['needs_review', 'need_decision', 'review', 'ambiguous'].includes(
                            String(detail.identity_status || '')
                              .trim()
                              .toLowerCase(),
                          )
                        ? 'warn'
                        : 'muted'
                  }`}
                >
                  {alreadyMatched
                    ? 'Matched'
                    : ['needs_review', 'need_decision', 'review', 'ambiguous'].includes(
                          String(detail.identity_status || '')
                            .trim()
                            .toLowerCase(),
                        )
                      ? 'Need decision'
                      : 'Unmatched'}
                </span>
              </strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Status</span>
              <strong
                title={String(detail.recent_change_detail || detail.recent_change_display || '')}
              >
                {String(detail.recent_change_display || '').trim() === '✓' ? (
                  <span className="status-glyph" aria-label="Complete">
                    ✓
                  </span>
                ) : String(detail.recent_change_display || '').trim() ? (
                  <span className="status-glyph" aria-label="Edited">
                    {String(detail.recent_change_display).trim()}
                  </span>
                ) : (
                  <span className="status-badge status-warn">Incomplete</span>
                )}
              </strong>
            </div>
          </div>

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

          <h3>Look up on Discogs</h3>
          <p className="muted small">
            Type a year, an album name, or a catalog number. Pick the cover, then Use this — same as
            Streamlit pressing search.
          </p>
          <div className="toolbar">
            <input
              value={pressingQuery}
              onChange={(e) => setPressingQuery(e.target.value)}
              placeholder="1972, 女記者, or MR 3037"
              aria-label="Discogs year album or catalog"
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
              This listing looks like a {listingDiscCount >= 2 ? `${listingDiscCount}×` : 'multi-disc '}
              set. Prefer a Discogs catno that covers every disc (for example MR9949/50, not only
              MR9949).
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
                        {[hit.catno, hit.year, hit.country, formats].filter(Boolean).join(' · ')}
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

          <h3>Pressing identification</h3>
          <div className="form form-4">
            <TextField
              label="Catalog / matrix number"
              value={catalogNumber}
              onChange={setCatalogNumber}
              help="Optional for magazines, photos, and photobooks — classify from the title."
            />
            <SelectField
              label="Region"
              value={REGION_OPTIONS.includes(region as (typeof REGION_OPTIONS)[number]) ? region : 'Other'}
              options={REGION_OPTIONS}
              onChange={setRegion}
            />
            <TextField
              label="Disc count"
              value={discCount}
              onChange={setDiscCount}
              type="number"
              help="1 is a single sleeve. 2 is a double LP / gatefold. 3 is a trifold. 4 or 5 is a box set. Discogs Gatefold / Trifold descriptions map here."
            />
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
                // Selected value shows 2×LP when disc count > 1 (Discogs qty).
                if (option === mediaType) {
                  return mediaLabelWithDiscCount(option, discCount) || base
                }
                return base
              }}
              help={
                'Discogs Vinyl + 7" / Maxi-Single / EP becomes EP / 7" or 12". A 2-disc LP stays media LP with disc count 2 (shown as 2×LP). Magazines classify from the title without a catalog number.'
              }
            />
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
          {copyIsSealed && (
            <p className="muted small">
              A sealed copy is S on the {profile.mediaLabel.toLowerCase()}
              {profile.coverLabel ? ` and the ${profile.coverLabel.toLowerCase()}` : ''}.
            </p>
          )}
          <div className="form form-4">
            <SelectField
              label={profile.mediaLabel}
              value={gradeOptions.includes(conditionMedia) ? conditionMedia : 'Automatic / unset'}
              options={gradeOptions}
              onChange={setConditionMedia}
              disabled={copyIsSealed}
              help={
                copyIsSealed
                  ? 'A sealed copy is graded S.'
                  : `${profile.help || ''} M or S on ${
                      hasCoverGrade
                        ? `${profile.mediaLabel.toLowerCase()} and ${profile.coverLabel.toLowerCase()}`
                        : profile.mediaLabel.toLowerCase()
                    } sets Sealed to Yes.`
              }
            />
            {profile.coverLabel ? (
              <SelectField
                label={profile.coverLabel}
                value={gradeOptions.includes(conditionCover) ? conditionCover : 'Automatic / unset'}
                options={gradeOptions}
                onChange={setConditionCover}
                disabled={copyIsSealed}
                help={
                  copyIsSealed
                    ? 'A sealed copy is graded S.'
                    : 'M or S here with the record/disc also M or S sets Sealed to Yes.'
                }
              />
            ) : null}
          </div>

          <h3>Edition and completeness</h3>
          <div className="form form-4">
            {showObi && (
              <SelectField
                label="Obi"
                value={obi}
                options={LP_OBI_OPTIONS}
                onChange={setObi}
                help="Japan only. Missing the obi means the pressing included one and this copy does not. Factory no obi means this pressing never included one."
              />
            )}
            <SelectField
              label={profile.insertLabel}
              value={insertLocked ? 'Factory no insert' : insert}
              options={LP_INSERT_OPTIONS}
              onChange={setInsert}
              disabled={insertLocked}
              help="Missing the insert: pressing included an insert (poster still independent). Missing insert only: pressing was insert-only and this copy lacks that sheet — poster stays out. Insert only / pin-up as the insert: sheet is here, no separate poster."
            />
            {showPoster && (
              <SelectField
                label={profile.posterLabel || 'Poster / pin-up'}
                value={forceFactoryNoPoster ? 'Factory no poster' : poster}
                options={LP_POSTER_OPTIONS}
                onChange={setPoster}
                disabled={posterLocked}
                help="Factory no insert also means factory no poster, unless you pick Poster only / pin-up is the poster / Missing poster only. Missing the poster: pressing included a poster (insert still independent). Poster only / pin-up as the poster: that sheet is here, no insert."
              />
            )}
            <SelectField label="Rental" value={rental} options={TRI_STATE_OPTIONS} onChange={setRental} />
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
              help={
                canSeal
                  ? 'Yes because Record/Jacket (or Disc/Case) are M or S. Change a grade below mint to clear sealed.'
                  : 'No. A copy graded below mint is not sealed. Set both grades to M or S first.'
              }
            />
          </div>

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
            <span>Completeness / pressing notes</span>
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
              <strong className="small">Seller description</strong>
              <button
                className="btn"
                type="button"
                disabled={!sellerDescription}
                title="Copy the listing description into Collector notes"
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
        </>
      )}
    </section>
  )
}
