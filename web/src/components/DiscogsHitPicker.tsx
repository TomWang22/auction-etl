import { useEffect, useMemo, useState } from 'react'
import type { Row } from '../lib/api'
import {
  annotateDiscogsTwins,
  soloHitsFromMeta,
  twinGroupsFromMeta,
  type TwinHitMeta,
} from '../lib/discogsTwins'
import { formatCell } from '../lib/rows'

function hitThumb(hit: Row): string {
  return String(hit.thumb || hit.discogs_thumb_url || '')
}

function formatLine(hit: Row, opts?: { skipCatno?: boolean }): string {
  const formats = Array.isArray(hit.format)
    ? hit.format.join(', ')
    : formatCell(hit.format)
  const multiHint = hit.covers_multi_disc ? ' · covers multi-disc' : ''
  const parts = opts?.skipCatno
    ? [hit.year, hit.country, formats]
    : [hit.catno, hit.year, hit.country, formats]
  return parts.filter(Boolean).join(' · ') + multiHint
}

type Props = {
  hits: Row[]
  applying: number | null
  onUse: (releaseId: number, hit: Row) => void
  /** Listing title — used only for the warning copy. */
  listingHint?: string
}

function TwinCard({
  meta,
  applying,
  pendingId,
  onPick,
}: {
  meta: TwinHitMeta
  applying: number | null
  pendingId: number | null
  onPick: (meta: TwinHitMeta) => void
}) {
  const thumb = hitThumb(meta.hit)
  const pending = pendingId === meta.id
  const busy = applying === meta.id
  const peerNote =
    meta.twinPeers.length > 0
      ? `Also matched: ${meta.twinPeers.slice(0, 3).join(', ')}`
      : ''
  return (
    <div
      className={`discogs-twin-card${pending ? ' discogs-twin-card-pending' : ''}${
        meta.hit.covers_multi_disc ? ' discogs-hit-preferred' : ''
      }`}
    >
      {thumb ? (
        <img src={thumb} alt="" referrerPolicy="no-referrer" />
      ) : (
        <div className="discogs-twin-empty" aria-hidden />
      )}
      <div className="discogs-twin-body">
        <strong className="discogs-twin-catno">
          {meta.catno || `Discogs #${meta.id}`}
        </strong>
        <span className="discogs-twin-title">{formatCell(meta.hit.title)}</span>
        <span className="muted small">{formatLine(meta.hit, { skipCatno: true })}</span>
        {pending && peerNote ? (
          <span className="status-badge status-warn">{peerNote}</span>
        ) : null}
      </div>
      <button
        className={`btn ${pending ? 'primary' : ''}`}
        type="button"
        disabled={busy}
        onClick={() => onPick(meta)}
      >
        {busy ? '…' : pending ? 'Confirm this release' : 'Use this'}
      </button>
    </div>
  )
}

function SoloRow({
  meta,
  applying,
  onUse,
}: {
  meta: TwinHitMeta
  applying: number | null
  onUse: (releaseId: number, hit: Row) => void
}) {
  const thumb = hitThumb(meta.hit)
  const busy = applying === meta.id
  return (
    <div
      className={`discogs-hit${meta.hit.covers_multi_disc ? ' discogs-hit-preferred' : ''}`}
    >
      {thumb ? (
        <img src={thumb} alt="" referrerPolicy="no-referrer" />
      ) : (
        <div className="discogs-hit-empty" />
      )}
      <div className="discogs-hit-body">
        <strong>{formatCell(meta.hit.title)}</strong>
        <span className="muted small">{formatLine(meta.hit)}</span>
      </div>
      <button
        className="btn primary"
        type="button"
        disabled={busy}
        onClick={() => onUse(meta.id, meta.hit)}
      >
        {busy ? '…' : 'Use this'}
      </button>
    </div>
  )
}

/**
 * Discogs search results with twin-sleeve treatment for lookalike catalogs.
 * Competing Best Hits-style cards get a side-by-side grid and a second tap
 * so the first familiar cover cannot silently become “Matched.”
 */
export default function DiscogsHitPicker({
  hits,
  applying,
  onUse,
  listingHint,
}: Props) {
  const metas = useMemo(() => annotateDiscogsTwins(hits), [hits])
  const twinGroups = useMemo(() => twinGroupsFromMeta(metas), [metas])
  const solos = useMemo(() => soloHitsFromMeta(metas), [metas])
  const [pendingTwinId, setPendingTwinId] = useState<number | null>(null)

  useEffect(() => {
    setPendingTwinId(null)
  }, [hits])

  if (!hits.length) return null

  function pickTwin(meta: TwinHitMeta) {
    if (pendingTwinId === meta.id) {
      setPendingTwinId(null)
      onUse(meta.id, meta.hit)
      return
    }
    setPendingTwinId(meta.id)
  }

  const competingCatnos = [
    ...new Set(
      twinGroups.flatMap((group) =>
        group.map((m) => m.catno || `#${m.id}`).filter(Boolean),
      ),
    ),
  ]

  return (
    <div className="discogs-hit-picker">
      {twinGroups.length > 0 ? (
        <div className="discogs-twin-banner" role="status">
          <strong>Lookalike sleeves — different catalogs</strong>
          <p className="muted small" style={{ margin: '0.25rem 0 0' }}>
            {listingHint
              ? `“${listingHint}” can match more than one Discogs release. `
              : null}
            Competing catalogs: {competingCatnos.join(' · ')}. Compare year and
            catalog on the sleeve, then tap twice to confirm — a wrong pick looks
            “Matched” and poisons comps.
          </p>
        </div>
      ) : null}

      {twinGroups.map((group) => (
        <div
          key={group[0]?.twinGroupId || group[0]?.id}
          className="discogs-twin-grid"
          role="list"
        >
          {group.map((meta) => (
            <div key={meta.id} role="listitem">
              <TwinCard
                meta={meta}
                applying={applying}
                pendingId={pendingTwinId}
                onPick={pickTwin}
              />
            </div>
          ))}
        </div>
      ))}

      {solos.length > 0 && twinGroups.length > 0 ? (
        <p className="muted small" style={{ marginTop: '0.65rem' }}>
          Other Discogs hits
        </p>
      ) : null}

      {solos.length > 0 ? (
        <div className="discogs-hits">
          {solos.map((meta) => (
            <SoloRow
              key={meta.id}
              meta={meta}
              applying={applying}
              onUse={(id, hit) => {
                setPendingTwinId(null)
                onUse(id, hit)
              }}
            />
          ))}
        </div>
      ) : null}
    </div>
  )
}
