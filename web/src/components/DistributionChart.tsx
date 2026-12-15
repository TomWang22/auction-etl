/** Simple marketplace price distribution (min / quartiles / max). */

export type DistSeries = {
  label: string
  values: number[]
}

function quantile(sorted: number[], q: number): number {
  if (!sorted.length) return 0
  const pos = (sorted.length - 1) * q
  const base = Math.floor(pos)
  const rest = pos - base
  const next = sorted[base + 1]
  if (next === undefined) return sorted[base]
  return sorted[base] + rest * (next - sorted[base])
}

export default function DistributionChart({
  title,
  subtitle,
  series,
  height = 360,
}: {
  title: string
  subtitle?: string
  series: DistSeries[]
  height?: number
}) {
  const usable = series
    .map((row) => {
      const values = row.values.filter((v) => Number.isFinite(v)).sort((a, b) => a - b)
      if (!values.length) return null
      return {
        label: row.label,
        min: values[0],
        q1: quantile(values, 0.25),
        median: quantile(values, 0.5),
        q3: quantile(values, 0.75),
        max: values[values.length - 1],
        count: values.length,
      }
    })
    .filter((row): row is NonNullable<typeof row> => row != null)

  if (!usable.length) {
    return (
      <div className="chart-card">
        <h3>{title}</h3>
        {subtitle && <p className="muted small">{subtitle}</p>}
        <p className="muted small">No prices are available.</p>
      </div>
    )
  }

  const all = usable.flatMap((row) => [row.min, row.max])
  const minY = Math.min(...all)
  const maxY = Math.max(...all)
  const span = Math.max(maxY - minY, 1)
  const pad = { top: 24, right: 20, bottom: 48, left: 56 }
  const width = Math.max(420, usable.length * 110)
  const innerW = width - pad.left - pad.right
  const innerH = height - pad.top - pad.bottom
  const slot = innerW / usable.length
  const boxW = Math.min(48, slot * 0.45)

  function sy(value: number) {
    return pad.top + (1 - (value - minY) / span) * innerH
  }

  return (
    <div className="chart-card">
      <h3>{title}</h3>
      {subtitle && <p className="muted small">{subtitle}</p>}
      <svg viewBox={`0 0 ${width} ${height}`} className="scatter-svg" role="img" aria-label={title}>
        {usable.map((row, index) => {
          const cx = pad.left + slot * index + slot / 2
          const yMin = sy(row.min)
          const yMax = sy(row.max)
          const yQ1 = sy(row.q1)
          const yQ3 = sy(row.q3)
          const yMed = sy(row.median)
          return (
            <g key={row.label}>
              <line x1={cx} y1={yMin} x2={cx} y2={yMax} className="box-whisker" />
              <line x1={cx - boxW / 2} y1={yMin} x2={cx + boxW / 2} y2={yMin} className="box-whisker" />
              <line x1={cx - boxW / 2} y1={yMax} x2={cx + boxW / 2} y2={yMax} className="box-whisker" />
              <rect
                x={cx - boxW / 2}
                y={Math.min(yQ1, yQ3)}
                width={boxW}
                height={Math.max(4, Math.abs(yQ3 - yQ1))}
                className="box-body"
              />
              <line x1={cx - boxW / 2} y1={yMed} x2={cx + boxW / 2} y2={yMed} className="box-median" />
              <text x={cx} y={height - 16} textAnchor="middle" className="chart-axis">
                {row.label.length > 10 ? `${row.label.slice(0, 9)}…` : row.label}
              </text>
              <title>
                {`${row.label}: n=${row.count} min $${row.min.toFixed(2)} median $${row.median.toFixed(2)} max $${row.max.toFixed(2)}`}
              </title>
            </g>
          )
        })}
        <text x={12} y={pad.top + 8} className="chart-axis" transform={`rotate(-90 12 ${pad.top + 48})`}>
          USD
        </text>
      </svg>
    </div>
  )
}
