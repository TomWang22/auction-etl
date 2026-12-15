/** Multi-series vertical bars (one stack per day / category) with hover breakdown. */

import { useMemo, useState } from 'react'

export type StackedSeries = {
  key: string
  label: string
  color: string
}

export type StackedPoint = {
  label: string
  values: Record<string, number>
}

const DEFAULT_COLORS = ['#2563eb', '#ff4b4b', '#09ab3b', '#c8920a', '#7c3aed', '#0f766e']

export default function StackedBarChart({
  title,
  subtitle,
  series,
  points,
  height = 220,
}: {
  title: string
  subtitle?: string
  series: StackedSeries[]
  points: StackedPoint[]
  height?: number
}) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null)

  const activeSeries = useMemo(
    () =>
      series.filter((item) => points.some((point) => Number(point.values[item.key] || 0) > 0)),
    [points, series],
  )
  const usable = useMemo(
    () =>
      points.filter((point) =>
        activeSeries.some((item) => Number(point.values[item.key] || 0) > 0),
      ),
    [activeSeries, points],
  )

  if (!usable.length || !activeSeries.length) {
    return (
      <div className="chart-card">
        <h3>{title}</h3>
        {subtitle && <p className="muted small">{subtitle}</p>}
        <p className="muted small">None yet.</p>
      </div>
    )
  }

  const totals = usable.map((point) =>
    activeSeries.reduce((sum, item) => sum + Number(point.values[item.key] || 0), 0),
  )
  const max = Math.max(...totals, 1)
  const width = Math.max(320, usable.length * 42)
  const chartH = height - 48
  const slot = (width - 24) / usable.length
  const barW = Math.min(28, Math.floor(slot) - 6)
  const hovered = hoverIndex == null ? null : usable[hoverIndex]
  const hoveredTotal = hoverIndex == null ? 0 : totals[hoverIndex]

  return (
    <div className="chart-card stacked-chart">
      <h3>{title}</h3>
      {subtitle && <p className="muted small">{subtitle}</p>}
      <div className="stacked-legend">
        {activeSeries.map((item) => (
          <span key={item.key} className="stacked-legend-item">
            <i style={{ background: item.color }} aria-hidden />
            {item.label}
          </span>
        ))}
      </div>
      <div
        className="stacked-chart-body"
        onMouseLeave={() => setHoverIndex(null)}
      >
        <svg viewBox={`0 0 ${width} ${height}`} className="vbar-svg" role="img" aria-label={title}>
          {usable.map((point, index) => {
            const x = 18 + index * slot
            let y = chartH
            const stackParts: Array<{
              key: string
              label: string
              value: number
              y: number
              h: number
              color: string
            }> = []
            for (const item of activeSeries) {
              const value = Number(point.values[item.key] || 0)
              if (value <= 0) continue
              const h = Math.max(2, (value / max) * (chartH - 20))
              y -= h
              stackParts.push({
                key: item.key,
                label: item.label,
                value,
                y,
                h,
                color: item.color,
              })
            }
            const active = hoverIndex === index
            return (
              <g
                key={`${point.label}-${index}`}
                className={active ? 'stacked-bar is-hover' : 'stacked-bar'}
                onMouseEnter={() => setHoverIndex(index)}
              >
                {/* Invisible hit target so thin segments / gaps still hover the whole day */}
                <rect
                  x={x - 2}
                  y={0}
                  width={barW + 4}
                  height={chartH}
                  fill="transparent"
                  className="stacked-hit"
                />
                {stackParts.map((part) => (
                  <rect
                    key={part.key}
                    x={x}
                    y={part.y}
                    width={barW}
                    height={part.h}
                    fill={part.color}
                    opacity={hoverIndex == null || active ? 1 : 0.45}
                    rx={part === stackParts[stackParts.length - 1] ? 3 : 0}
                  />
                ))}
                <text x={x + barW / 2} y={chartH + 14} textAnchor="middle" className="chart-axis">
                  {point.label.length > 6 ? `${point.label.slice(0, 5)}…` : point.label}
                </text>
              </g>
            )
          })}
        </svg>
        {hovered && (
          <div className="stacked-tooltip" role="status">
            <div className="stacked-tooltip-head">
              <strong>{hovered.label}</strong>
              <span className="muted small">{hoveredTotal.toLocaleString()} total</span>
            </div>
            <ul className="stacked-tooltip-list">
              {activeSeries.map((item) => {
                const value = Number(hovered.values[item.key] || 0)
                if (value <= 0) return null
                return (
                  <li key={item.key}>
                    <span className="stacked-tooltip-swatch" style={{ background: item.color }} />
                    <span>{item.label}</span>
                    <strong>{value.toLocaleString()}</strong>
                  </li>
                )
              })}
            </ul>
          </div>
        )}
      </div>
    </div>
  )
}

export function colorForSeries(index: number, key?: string): string {
  if (key) {
    const known: Record<string, string> = {
      'Yahoo Auctions': '#ff4b4b',
      'Yahoo フリマ': '#f97316',
      eBay: '#2563eb',
      Gripsweat: '#09ab3b',
      Buyee: '#7c3aed',
    }
    if (known[key]) return known[key]
  }
  return DEFAULT_COLORS[index % DEFAULT_COLORS.length]
}
