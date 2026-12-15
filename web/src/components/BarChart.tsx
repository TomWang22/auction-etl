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
  const rows = data.filter((d) => d.value > 0)
  if (!rows.length) {
    return (
      <div className="chart-card">
        <h3>{title}</h3>
        <p className="muted small">None yet.</p>
      </div>
    )
  }
  const max = Math.max(...rows.map((d) => d.value), 1)

  if (horizontal) {
    return (
      <div className="chart-card">
        <h3>{title}</h3>
        <div className="hbar-list" style={{ minHeight: height }}>
          {rows.map((row) => (
            <div key={row.label} className="hbar-row">
              <span className="hbar-label" title={row.label}>
                {row.label}
              </span>
              <div className="hbar-track">
                <div className="hbar-fill" style={{ width: `${(row.value / max) * 100}%` }} />
              </div>
              <span className="hbar-value">{row.value}</span>
            </div>
          ))}
        </div>
      </div>
    )
  }

  const width = Math.max(280, rows.length * 48)
  const chartH = height - 40
  const barW = Math.min(36, Math.floor((width - 24) / rows.length) - 8)

  return (
    <div className="chart-card">
      <h3>{title}</h3>
      <svg viewBox={`0 0 ${width} ${height}`} className="vbar-svg" role="img" aria-label={title}>
        {rows.map((row, index) => {
          const h = Math.max(2, (row.value / max) * (chartH - 24))
          const x = 20 + index * ((width - 24) / rows.length)
          const y = chartH - h
          return (
            <g key={row.label}>
              <rect x={x} y={y} width={barW} height={h} rx={4} className="vbar-fill" />
              <text x={x + barW / 2} y={chartH + 14} textAnchor="middle" className="chart-axis">
                {row.label.length > 8 ? `${row.label.slice(0, 7)}…` : row.label}
              </text>
              <title>{`${row.label}: ${row.value}`}</title>
            </g>
          )
        })}
      </svg>
    </div>
  )
}
