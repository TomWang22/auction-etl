import type { ICellRendererParams } from 'ag-grid-community'
import type { Row } from '../lib/api'

const LABELS: Record<string, string> = {
  filled_auto: 'Matched',
  filled_manual: 'Matched',
  matched: 'Matched',
  confirmed: 'Matched',
  // Collection + Review: say what to do, not just "open".
  needs_review: 'Confirm Discogs',
  need_decision: 'Confirm Discogs',
  review: 'Confirm Discogs',
  ambiguous: 'Confirm Discogs',
  unmatched: 'Pick Discogs',
  unknown: 'Pick Discogs',
  new: 'Pick Discogs',
}

function toneFor(label: string): string {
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

export default function StatusBadge(props: ICellRendererParams<Row>) {
  const field = String(props.colDef?.field || '')
  if (field === 'recent_change_display') {
    const glyph = String(props.value ?? props.data?.recent_change_display ?? '').trim()
    const detail = String(props.data?.recent_change_detail || props.data?.review_progress || '')
    if (!glyph) {
      return <span className="status-glyph muted" title={detail || 'Not done yet'} />
    }
    return (
      <span className="status-glyph" title={detail || glyph}>
        {glyph}
      </span>
    )
  }

  const raw = String(props.value ?? '').trim()
  if (!raw) return null
  const key = raw.toLowerCase()
  const label = LABELS[key] || raw.replace(/_/g, ' ')
  return <span className={`status-badge status-${toneFor(label)}`}>{label}</span>
}
