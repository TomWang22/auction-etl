/** Multi-series vertical bars (one stack per day / category). */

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
  const activeSeries = series.filter((item) =>
    points.some((point) => Number(point.values[item.key] || 0) > 0),
  )
  const usable = points.filter((point) =>
    activeSeries.some((item) => Number(point.values[item.key] || 0) > 0),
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
  const barW = Math.min(28, Math.floor((width - 28) / usable.length) - 6)

  return (
    <div className="chart-card">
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
      <svg viewBox={`0 0 ${width} ${height}`} className="vbar-svg" role="img" aria-label={title}>
        {usable.map((point, index) => {
          const x = 18 + index * ((width - 24) / usable.length)
          let y = chartH
          const stackParts: Array<{ key: string; value: number; y: number; h: number; color: string }> =
            []
          for (const item of activeSeries) {
            const value = Number(point.values[item.key] || 0)
            if (value <= 0) continue
            const h = Math.max(2, (value / max) * (chartH - 20))
            y -= h
            stackParts.push({ key: item.key, value, y, h, color: item.color })
          }
          return (
            <g key={`${point.label}-${index}`}>
              {stackParts.map((part) => (
                <rect
                  key={part.key}
                  x={x}
                  y={part.y}
                  width={barW}
                  height={part.h}
                  fill={part.color}
                  rx={part === stackParts[stackParts.length - 1] ? 3 : 0}
                >
                  <title>{`${point.label} · ${part.key}: ${part.value}`}</title>
                </rect>
              ))}
              <text x={x + barW / 2} y={chartH + 14} textAnchor="middle" className="chart-axis">
                {point.label.length > 6 ? `${point.label.slice(0, 5)}…` : point.label}
              </text>
            </g>
          )
        })}
      </svg>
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
