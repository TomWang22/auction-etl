import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'
import DataGrid from './DataGrid'

interface Stat {
  label: string
  value: unknown
}

function toStats(stats: unknown): Stat[] {
  if (!stats) return []
  if (Array.isArray(stats)) {
    return stats.map((s, i) =>
      s && typeof s === 'object' && 'label' in s
        ? { label: String((s as Row).label), value: (s as Row).value }
        : { label: String(i + 1), value: s },
    )
  }
  if (typeof stats === 'object') {
    return Object.entries(stats as Row).map(([label, value]) => ({ label, value }))
  }
  return []
}

const RESERVED = new Set([
  'title',
  'description',
  'rows',
  'stats',
  'items',
  'data',
  'results',
  'listings',
  'total',
  'slug',
  'streamlit_path',
])

/** Renders stats cards, a grid for any row payload, and raw JSON for the remainder. */
export default function DataView({ payload }: { payload: unknown }) {
  const obj = payload && typeof payload === 'object' && !Array.isArray(payload) ? (payload as Row) : null
  const stats = toStats(obj?.stats)
  const { rows } = extractRows(payload)
  const extra = obj
    ? Object.fromEntries(Object.entries(obj).filter(([k]) => !RESERVED.has(k)))
    : rows.length === 0 && payload != null
      ? { value: payload }
      : {}
  const hasExtra = Object.keys(extra).length > 0

  return (
    <div className="stack">
      {stats.length > 0 && (
        <div className="stats">
          {stats.map((s) => (
            <div className="stat" key={s.label}>
              <div className="stat-label">{s.label.replace(/_/g, ' ')}</div>
              <div className="stat-value">{formatCell(s.value)}</div>
            </div>
          ))}
        </div>
      )}
      {rows.length > 0 && <DataGrid rows={rows} />}
      {hasExtra && <pre className="json">{JSON.stringify(extra, null, 2)}</pre>}
      {stats.length === 0 && rows.length === 0 && !hasExtra && <p className="muted">No data.</p>}
    </div>
  )
}
