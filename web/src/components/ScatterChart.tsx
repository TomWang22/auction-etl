export type ScatterPoint = {
  x: number
  y: number
  label?: string
  group?: string
}

const GROUP_COLORS = ['#ff4b4b', '#2563eb', '#09ab3b', '#b45309', '#7c3aed', '#0f766e']

export default function ScatterChart({
  title,
  points,
  xLabel = 'Sale date',
  yLabel = 'USD',
  height = 280,
}: {
  title: string
  points: ScatterPoint[]
  xLabel?: string
  yLabel?: string
  height?: number
}) {
  const usable = points.filter((p) => Number.isFinite(p.x) && Number.isFinite(p.y))
  if (!usable.length) {
    return (
      <div className="chart-card">
        <h3>{title}</h3>
        <p className="muted small">No dated sales with USD prices.</p>
      </div>
    )
  }

  const pad = { top: 16, right: 16, bottom: 36, left: 48 }
  const width = 640
  const innerW = width - pad.left - pad.right
  const innerH = height - pad.top - pad.bottom
  const xs = usable.map((p) => p.x)
  const ys = usable.map((p) => p.y)
  const minX = Math.min(...xs)
  const maxX = Math.max(...xs)
  const minY = Math.min(...ys)
  const maxY = Math.max(...ys)
  const spanX = Math.max(maxX - minX, 1)
  const spanY = Math.max(maxY - minY, 1)
  const median =
    [...ys].sort((a, b) => a - b)[Math.floor(ys.length / 2)] ?? 0
  const groups = [...new Set(usable.map((p) => p.group || 'sale'))]
  const color = (group?: string) =>
    GROUP_COLORS[Math.max(0, groups.indexOf(group || 'sale')) % GROUP_COLORS.length]

  function sx(x: number) {
    return pad.left + ((x - minX) / spanX) * innerW
  }
  function sy(y: number) {
    return pad.top + (1 - (y - minY) / spanY) * innerH
  }

  const medianY = sy(median)

  return (
    <div className="chart-card">
      <h3>{title}</h3>
      <svg viewBox={`0 0 ${width} ${height}`} className="scatter-svg" role="img" aria-label={title}>
        <line
          x1={pad.left}
          y1={medianY}
          x2={width - pad.right}
          y2={medianY}
          className="scatter-median"
        />
        {usable.map((point, index) => (
          <circle
            key={`${point.x}-${point.y}-${index}`}
            cx={sx(point.x)}
            cy={sy(point.y)}
            r={5}
            fill={color(point.group)}
            opacity={0.85}
          >
            <title>{point.label || `${point.y}`}</title>
          </circle>
        ))}
        <text x={pad.left} y={height - 8} className="chart-axis">
          {xLabel}
        </text>
        <text
          x={12}
          y={pad.top + 8}
          className="chart-axis"
          transform={`rotate(-90 12 ${pad.top + 40})`}
        >
          {yLabel}
        </text>
      </svg>
      <div className="chart-legend">
        {groups.map((group) => (
          <span key={group} className="legend-item">
            <i style={{ background: color(group) }} />
            {group}
          </span>
        ))}
        <span className="muted small">Median ${median.toFixed(2)}</span>
      </div>
    </div>
  )
}
