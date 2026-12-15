import { useEffect, useMemo, useState } from 'react'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import {
  LP_INSERT_OPTIONS,
  LP_OBI_OPTIONS,
  LP_POSTER_OPTIONS,
  REGION_OPTIONS,
  TRI_STATE_OPTIONS,
  autoConditionGrade,
  conditionGradeOptions,
  conditionProfile,
  editionPayload,
  gradesWhenSealed,
  insertChoiceFromRow,
  insertOwnsPoster,
  mediaFromDiscogs,
  obiChoiceFromRow,
  obiForRegion,
  posterChoiceFromRow,
  regionFromDiscogsCountry,
  sealedAllowedForGrades,
  sealedChoiceForGrades,
  triChoiceFromRow,
} from '../lib/completeness'
import { formatCell } from '../lib/rows'

function SelectField({
  label,
  value,
  options,
  onChange,
  disabled,
  help,
}: {
  label: string
  value: string
  options: readonly string[]
  onChange: (next: string) => void
  disabled?: boolean
  help?: string
}) {
  return (
    <label className="field" title={help}>
      <span>{label}</span>
      <select value={value} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        {options.map((option) => (
          <option key={option} value={option}>
            {option}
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
}: {
  label: string
  value: string
  onChange: (next: string) => void
  type?: string
}) {
  return (
    <label className="field">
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
  onSaved: () => void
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

  const [pressingQuery, setPressingQuery] = useState('')
  const [hits, setHits] = useState<Row[]>([])
  const [searching, setSearching] = useState(false)
  const [applying, setApplying] = useState<number | null>(null)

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
        setMediaType(
          String(row.manual_media_type || row.effective_media_type || row.media_type || ''),
        )
        setCatalogNumber(
          String(
            row.manual_catalog_number ||
              row.effective_catalog_number ||
              row.catalog_number ||
              '',
          ),
        )
        const regionValue = String(
          row.manual_region || row.effective_region || row.region || 'Automatic / unset',
        )
        setRegion(regionValue || 'Automatic / unset')
        setDiscCount(
          row.manual_disc_count != null
            ? String(row.manual_disc_count)
            : row.effective_disc_count != null
              ? String(row.effective_disc_count)
              : row.disc_count != null
                ? String(row.disc_count)
                : '',
        )
        const mediaForGrades = String(
          row.manual_media_type || row.effective_media_type || row.media_type || '',
        )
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
    (profile.kind === 'ep' && (poster === 'Yes' || poster === 'Missing the poster'))
  const posterLocked = insertOwnsPoster(insert)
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
    if (posterLocked) setPoster('Factory no poster')
  }, [posterLocked])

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

  async function save() {
    if (!detail) return
    setSaving(true)
    setError(null)
    setStatus(null)
    try {
      const edition = editionPayload({
        insert,
        poster: posterLocked ? 'Factory no poster' : poster,
        obi: showObi ? obi : 'No',
        region,
        rental,
        sticker,
        sealed,
      })
      const gradeOrNull = (value: string) =>
        !value || value === 'Automatic / unset' ? null : value
      const body: Row = {
        ...edition,
        manual_media_type: mediaType || null,
        manual_catalog_number: catalogNumber || null,
        manual_disc_count: discCount === '' ? null : Number(discCount),
        manual_condition_media: gradeOrNull(conditionMedia),
        manual_condition_cover: gradeOrNull(conditionCover),
      }
      const updated = await fetchJson<Row>(url, { method: 'PATCH', body: JSON.stringify(body) })
      setDetail(updated && typeof updated === 'object' ? { ...detail, ...updated } : { ...detail, ...body })
      setStatus('Saved')
      onSaved()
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

  function resolveRegion(source: Row, fallbackCountry?: unknown): string | null {
    return (
      regionFromDiscogsCountry(source.manual_region) ||
      regionFromDiscogsCountry(source.region) ||
      regionFromDiscogsCountry(source.country) ||
      regionFromDiscogsCountry(fallbackCountry)
    )
  }

  function paintFromDiscogs(source: Row, fallbackCountry?: unknown) {
    const catalog = String(source.catno || source.catalog_number || source.manual_catalog_number || '').trim()
    if (catalog) setCatalogNumber(catalog)

    const media =
      mediaFromDiscogs(source.format || source.format_detail, source.media_type || source.manual_media_type) ||
      String(source.manual_media_type || source.media_type || '').trim()
    if (media) setMediaType(media)

    const nextRegion = resolveRegion(source, fallbackCountry)
    if (nextRegion) setRegion(nextRegion)

    if (source.disc_count != null && source.disc_count !== '') {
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
        resolveRegion(applied, hitCountry) ||
        resolveRegion(listing, hitCountry) ||
        resolveRegion({ country: hitCountry } as Row)
      const merged: Row = {
        ...(detail || {}),
        ...listing,
        ...applied,
        catalog_number: applied.catalog_number || listing.catalog_number || listing.manual_catalog_number,
        manual_catalog_number:
          applied.catalog_number || listing.manual_catalog_number || listing.catalog_number,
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
      onSaved()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setApplying(null)
    }
  }

  const listingImage = String(detail?.image_url || detail?.listing_image_url || '')
  const discogsThumb = String(detail?.discogs_thumb_url || '')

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
          <div className="stat-row compact">
            {(
              [
                ['Starting', detail.start_price_usd ?? detail.starting_local],
                ['Sale', detail.final_price_usd ?? detail.hammer_local],
                ['Tax', detail.tax_usd ?? detail.tax_local],
                ['Total USD', detail.gross_price_usd ?? detail.total_usd],
                ['Bids', detail.bid_count],
                ['Identity', detail.identity_status],
              ] as Array<[string, unknown]>
            ).map(([label, value]) => (
              <div className="stat-chip" key={label}>
                <span className="muted small">{label}</span>
                <strong>{formatCell(value)}</strong>
              </div>
            ))}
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

          {hits.length > 0 && (
            <div className="discogs-hits">
              {hits.map((hit, index) => {
                const id = hitId(hit)
                const thumb = hitThumb(hit)
                const formats = Array.isArray(hit.format)
                  ? hit.format.join(', ')
                  : formatCell(hit.format)
                return (
                  <div className="discogs-hit" key={`${id || 'hit'}-${index}`}>
                    {thumb ? (
                      <img src={thumb} alt="" referrerPolicy="no-referrer" />
                    ) : (
                      <div className="discogs-hit-empty" />
                    )}
                    <div className="discogs-hit-body">
                      <strong>{formatCell(hit.title)}</strong>
                      <span className="muted small">
                        {[hit.catno, hit.year, hit.country, formats].filter(Boolean).join(' · ')}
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
            <TextField label="Catalog / matrix number" value={catalogNumber} onChange={setCatalogNumber} />
            <SelectField
              label="Region"
              value={REGION_OPTIONS.includes(region as (typeof REGION_OPTIONS)[number]) ? region : 'Other'}
              options={REGION_OPTIONS}
              onChange={setRegion}
            />
            <TextField label="Disc count" value={discCount} onChange={setDiscCount} type="number" />
            <TextField label="Media type" value={mediaType} onChange={setMediaType} />
          </div>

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
              value={insert}
              options={LP_INSERT_OPTIONS}
              onChange={setInsert}
              help="Insert only / pin-up as the insert means there is no separate poster."
            />
            {showPoster && (
              <SelectField
                label={profile.posterLabel || 'Poster / pin-up'}
                value={posterLocked ? 'Factory no poster' : poster}
                options={LP_POSTER_OPTIONS}
                onChange={setPoster}
                disabled={posterLocked}
                help="Some copies have an insert but no poster. Factory no poster means the pressing never included one."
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
        </>
      )}
    </section>
  )
}
