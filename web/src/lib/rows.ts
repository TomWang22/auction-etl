import type { ColDef } from 'ag-grid-community'
import type { Row } from './api'

export interface RowsPayload {
  rows: Row[]
  total?: number
}

const ROW_KEYS = ['rows', 'items', 'listings', 'data', 'results']

function isRowArray(v: unknown): v is Row[] {
  return Array.isArray(v) && v.every((r) => r && typeof r === 'object' && !Array.isArray(r))
}

/** Accepts a bare array or an object wrapping rows under a common key. */
export function extractRows(payload: unknown): RowsPayload {
  if (isRowArray(payload)) return { rows: payload }
  if (payload && typeof payload === 'object') {
    const obj = payload as Record<string, unknown>
    for (const k of ROW_KEYS) {
      if (isRowArray(obj[k])) {
        const total = typeof obj.total === 'number' ? obj.total : undefined
        return { rows: obj[k] as Row[], total }
      }
    }
  }
  return { rows: [] }
}

export function columnsFor(rows: Row[], max = 40): ColDef[] {
  const keys: string[] = []
  const seen = new Set<string>()
  for (const r of rows.slice(0, 50)) {
    for (const k of Object.keys(r)) {
      if (!seen.has(k)) {
        seen.add(k)
        keys.push(k)
      }
    }
  }
  return keys.slice(0, max).map((k) => ({
    field: k,
    headerName: k.replace(/_/g, ' '),
    valueFormatter: (p) => formatCell(p.value),
    tooltipValueGetter: (p) => formatCell(p.value),
  }))
}

export function formatCell(v: unknown): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}
