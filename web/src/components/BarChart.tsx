/** Simple bar chart with hover breakdown (label, value, share). */

import { useMemo, useState } from 'react'

export type BarDatum = { label: string; value: number }

export default function BarChart({
  title,
  data,
  horizontal = false,
  height = 220,
}: {
  title: string
  data: BarDatum[]
  horizontal?: boolean
  height?: number
}) {
  const [hoverKey, setHoverKey] = useState<string | null>(null)
  const rows = useMemo(() => data.filter((d) => d.value > 0), [data])
  const total = useMemo(() => rows.reduce((sum, row) => sum + row.value, 0), [rows])
  const max = Math.max(...rows.map((d) => d.value), 1)
  const hovered = hoverKey == null ? null : rows.find((row) => row.label === hoverKey) || null

  if (!rows.length) {
    return (
      <div className="chart-card">
        <h3>{title}</h3>
        <p className="muted small">None yet.</p>
      </div>
    )
  }

  const tooltip = hovered ? (
    <div className="chart-tooltip" role="status">
      <strong>{hovered.label}</strong>
      <span>{hovered.value.toLocaleString()}</span>
      {total > 0 && (
        <span className="muted small">
          {((hovered.value / total) * 100).toFixed(1)}% of chart
        </span>
      )}
    </div>
  ) : null

  if (horizontal) {
    return (
      <div className="chart-card chart-card-interactive" onMouseLeave={() => setHoverKey(null)}>
        <h3>{title}</h3>
        <div className="hbar-list" style={{ minHeight: height }}>
          {rows.map((row) => {
            const active = hoverKey === row.label
            return (
              <div
                key={row.label}
                className={active ? 'hbar-row is-hover' : 'hbar-row'}
                onMouseEnter={() => setHoverKey(row.label)}
              >
                <span className="hbar-label" title={row.label}>
                  {row.label}
                </span>
                <div className="hbar-track">
                  <div
                    className="hbar-fill"
                    style={{
                      width: `${(row.value / max) * 100}%`,
                      opacity: hoverKey == null || active ? 1 : 0.45,
                    }}
                  />
                </div>
                <span className="hbar-value">{row.value.toLocaleString()}</span>
              </div>
            )
          })}
        </div>
        {tooltip}
      </div>
    )
  }

  const width = Math.max(280, rows.length * 48)
  const chartH = height - 40
  const slot = (width - 24) / rows.length
  const barW = Math.min(36, Math.floor(slot) - 8)

  return (
    <div className="chart-card chart-card-interactive" onMouseLeave={() => setHoverKey(null)}>
      <h3>{title}</h3>
      <div className="vbar-wrap">
        <svg viewBox={`0 0 ${width} ${height}`} className="vbar-svg" role="img" aria-label={title}>
          {rows.map((row, index) => {
            const h = Math.max(2, (row.value / max) * (chartH - 24))
            const x = 20 + index * slot
            const y = chartH - h
            const active = hoverKey === row.label
            return (
              <g
                key={row.label}
                className={active ? 'vbar-group is-hover' : 'vbar-group'}
                onMouseEnter={() => setHoverKey(row.label)}
              >
                <rect x={x - 2} y={0} width={barW + 4} height={chartH} fill="transparent" />
                <rect
                  x={x}
                  y={y}
                  width={barW}
                  height={h}
                  rx={4}
                  className="vbar-fill"
                  opacity={hoverKey == null || active ? 1 : 0.4}
                />
                <text x={x + barW / 2} y={chartH + 14} textAnchor="middle" className="chart-axis">
                  {row.label.length > 8 ? `${row.label.slice(0, 7)}…` : row.label}
                </text>
              </g>
            )
          })}
        </svg>
        {tooltip}
      </div>
    </div>
  )
}
