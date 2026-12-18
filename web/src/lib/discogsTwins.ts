import type { Row } from './api'

/** Weak title stems that make different catalogs look like the same sleeve. */
const WEAK_STEMS = [
  'アルバム',
  'album',
  'collection',
  'コレクション',
  'ベスト',
  'ヒット',
  'best',
  'hits',
  'thebest',
  'bestof',
  'greatesthits',
  'オリジナル',
  'original',
] as const

export type TwinHitMeta = {
  id: number
  hit: Row
  catno: string
  catKey: string
  stem: string
  twinGroupId: string | null
  twinPeers: string[]
}

function hitId(hit: Row): number | null {
  const raw = hit.id ?? hit.discogs_id ?? hit.release_id
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? n : null
}

/** Drop Discogs "Artist - Title" lead so album stems compare. */
export function albumTail(title: unknown): string {
  const raw = String(title || '').trim()
  if (!raw) return ''
  const dash = raw.lastIndexOf(' - ')
  if (dash >= 0 && dash + 3 < raw.length) return raw.slice(dash + 3).trim()
  return raw
}

/** Compact title for twin grouping — Best Hits / ベスト・ヒット collapse together. */
export function foldAlbumStem(title: unknown): string {
  let s = albumTail(title).toLowerCase()
  s = s.replace(/・/g, '')
  s = s.replace(/[^a-z0-9\u3040-\u30ff\u4e00-\u9fff]+/g, '')
  for (const weak of WEAK_STEMS) {
    s = s.split(weak.toLowerCase()).join('')
  }
  // Bare ベストヒット / besthit after stripping generics → one family.
  const compact = albumTail(title)
    .toLowerCase()
    .replace(/・/g, '')
    .replace(/[^a-z0-9\u3040-\u30ff\u4e00-\u9fff]+/g, '')
  if (
    compact.includes('besthit') ||
    compact.includes('ベストヒット') ||
    (compact.includes('best') && compact.includes('hit'))
  ) {
    return 'besthit'
  }
  return s
}

export function foldCatno(catno: unknown): string {
  return String(catno || '')
    .replace(/[^a-z0-9]/gi, '')
    .toUpperCase()
}

/**
 * Mark lookalike Discogs cards that share a title stem but print different
 * catalogs — the MR 3037 vs Original Best Hits failure mode. Same catno /
 * format variants are not twins.
 */
export function annotateDiscogsTwins(hits: Row[]): TwinHitMeta[] {
  const metas: TwinHitMeta[] = []
  for (const hit of hits) {
    const id = hitId(hit)
    if (id == null) continue
    const catno = String(hit.catno || '').trim()
    const catKey = foldCatno(catno)
    const stem = foldAlbumStem(hit.title)
    metas.push({
      id,
      hit,
      catno,
      catKey,
      stem,
      twinGroupId: null,
      twinPeers: [],
    })
  }

  const byStem = new Map<string, TwinHitMeta[]>()
  for (const meta of metas) {
    if (!meta.stem || meta.stem.length < 4) continue
    const bucket = byStem.get(meta.stem) || []
    bucket.push(meta)
    byStem.set(meta.stem, bucket)
  }

  for (const [stem, bucket] of byStem) {
    const catKeys = new Set(bucket.map((m) => m.catKey).filter(Boolean))
    if (catKeys.size < 2) continue
    const groupId = `twin:${stem}`
    const peerLabels = [
      ...new Set(
        bucket
          .map((m) => m.catno || `#${m.id}`)
          .filter(Boolean)
          .map(String),
      ),
    ]
    for (const meta of bucket) {
      meta.twinGroupId = groupId
      meta.twinPeers = peerLabels.filter(
        (label) => label !== (meta.catno || `#${meta.id}`),
      )
    }
  }

  return metas
}

export function twinGroupsFromMeta(metas: TwinHitMeta[]): TwinHitMeta[][] {
  const groups = new Map<string, TwinHitMeta[]>()
  for (const meta of metas) {
    if (!meta.twinGroupId) continue
    const list = groups.get(meta.twinGroupId) || []
    list.push(meta)
    groups.set(meta.twinGroupId, list)
  }
  return [...groups.values()].filter((g) => g.length >= 2)
}

export function soloHitsFromMeta(metas: TwinHitMeta[]): TwinHitMeta[] {
  return metas.filter((m) => !m.twinGroupId)
}
