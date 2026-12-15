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
  const raw = String(props.value ?? '').trim()
  if (!raw) return null
  const key = raw.toLowerCase()
  const label = LABELS[key] || raw.replace(/_/g, ' ')
  return <span className={`status-badge status-${toneFor(label)}`}>{label}</span>
}
