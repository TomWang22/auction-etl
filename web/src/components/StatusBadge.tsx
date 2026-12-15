import type { ICellRendererParams } from 'ag-grid-community'
import type { Row } from '../lib/api'

const LABELS: Record<string, string> = {
  filled_auto: 'Matched',
  filled_manual: 'Matched',
  matched: 'Matched',
  confirmed: 'Matched',
  needs_review: 'Need decision',
  need_decision: 'Need decision',
  review: 'Need decision',
  ambiguous: 'Need decision',
  unmatched: 'Unmatched',
  unknown: 'Unmatched',
  new: 'Unmatched',
}

function toneFor(label: string): string {
  switch (label) {
    case 'Matched':
      return 'ok'
    case 'Need decision':
      return 'warn'
    case 'Unmatched':
      return 'muted'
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
