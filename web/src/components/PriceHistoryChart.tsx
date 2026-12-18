/** Streamlit-parity price timeline: date × price with axes, reference lines, rich hover. */

import { useMemo, useState } from 'react'
import type { CSSProperties } from 'react'

export type PriceHistoryPoint = {
  x: number
  y: number
  marketplace: string
  saleType: string
  bidCount: number | null
  seller: string
  completedLabel: string
  displayPriceLabel: string
  nativePriceLabel: string
  mediaCondition: string
  coverCondition: string
  auctionRunLabel?: string
  title?: string
  /** Bought = this account's purchased (owned) copy; Market = comparable. */
  ownership?: 'Bought' | 'Market'
}

const BOUGHT_FILL = '#c9a227'

const MARKET_COLORS = ['#4c78a8', '#e45756', '#72b7b2', '#f58518', '#54a24b', '#b279a2', '#ff9da6']

function formatAxisDate(ms: number): string {
  const d = new Date(ms)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleDateString(undefined, { month: 'short', year: 'numeric', timeZone: 'UTC' })
}

function niceTicks(min: number, max: number, count: number): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [0]
  if (min === max) {
    const pad = Math.abs(min) * 0.05 || 1
    return [min - pad, min, min + pad]
  }
  const span = max - min
  const rough = span / Math.max(count - 1, 1)
  const pow = 10 ** Math.floor(Math.log10(rough))
  const candidates = [1, 2, 2.5, 5, 10].map((n) => n * pow)
  const step = candidates.find((n) => n >= rough) || candidates[candidates.length - 1]
  const start = Math.floor(min / step) * step
  const end = Math.ceil(max / step) * step
  const ticks: number[] = []
  for (let value = start; value <= end + step * 0.5; value += step) {
    ticks.push(Number(value.toPrecision(12)))
  }
  return ticks
}

export default function PriceHistoryChart({
  title,
  points,
  formatY,
  height = 420,
  undatedCount = 0,
}: {
  title: string
  points: PriceHistoryPoint[]
  formatY: (value: number) => string
  height?: number
  undatedCount?: number
}) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null)

  const usable = useMemo(
    () => points.filter((p) => Number.isFinite(p.x) && Number.isFinite(p.y)),
    [points],
  )

  const stats = useMemo(() => {
    if (!usable.length) return null
    const ys = usable.map((p) => p.y).sort((a, b) => a - b)
    const sum = ys.reduce((acc, value) => acc + value, 0)
    return {
      median: ys[Math.floor((ys.length - 1) / 2)],
      mean: sum / ys.length,
      min: ys[0],
      max: ys[ys.length - 1],
    }
  }, [usable])

  const markets = useMemo(() => {
    const names = [...new Set(usable.map((p) => p.marketplace || 'sale'))]
    return names
  }, [usable])

  const hasBought = useMemo(
    () => usable.some((p) => p.ownership === 'Bought'),
    [usable],
  )

  const color = (marketplace: string) =>
    MARKET_COLORS[Math.max(0, markets.indexOf(marketplace)) % MARKET_COLORS.length]

  if (!usable.length) {
    return (
      <div className="chart-card">
        <h3>{title}</h3>
        <p className="muted small">No dated sales with convertible prices.</p>
        {undatedCount > 0 && (
          <p className="muted small">
            {undatedCount} sold {undatedCount === 1 ? 'listing has' : 'listings have'} no stored
            sale date, so they stay in the list below and not on the timeline.
          </p>
        )}
      </div>
    )
  }

  const pad = { top: 28, right: 24, bottom: 48, left: 64 }
  const width = 720
  const innerW = width - pad.left - pad.right
  const innerH = height - pad.top - pad.bottom
  const xs = usable.map((p) => p.x)
  const ys = usable.map((p) => p.y)
  let minX = Math.min(...xs)
  let maxX = Math.max(...xs)
  let minY = Math.min(...ys)
  let maxY = Math.max(...ys)
  if (minX === maxX) {
    const day = 86_400_000
    minX -= day * 7
    maxX += day * 7
  }
  if (minY === maxY) {
    const padY = Math.abs(minY) * 0.08 || 1
    minY -= padY
    maxY += padY
  } else {
    const padY = (maxY - minY) * 0.08
    minY -= padY
    maxY += padY
  }
  const spanX = Math.max(maxX - minX, 1)
  const spanY = Math.max(maxY - minY, 1)
  const xTicks = niceTicks(minX, maxX, 5)
  const yTicks = niceTicks(minY, maxY, 5)

  function sx(x: number) {
    return pad.left + ((x - minX) / spanX) * innerW
  }
  function sy(y: number) {
    return pad.top + (1 - (y - minY) / spanY) * innerH
  }

  const bidValues = usable
    .map((p) => p.bidCount)
    .filter((n): n is number => n != null && Number.isFinite(n) && n > 0)
  const bidMin = bidValues.length ? Math.min(...bidValues) : 1
  const bidMax = bidValues.length ? Math.max(...bidValues) : 1

  function radius(point: PriceHistoryPoint): number {
    const boughtBoost = point.ownership === 'Bought' ? 1.5 : 0
    if (point.saleType !== 'Auction' || point.bidCount == null || !Number.isFinite(point.bidCount)) {
      return 5.5 + boughtBoost
    }
    if (bidMax <= bidMin) return 7 + boughtBoost
    const t = (point.bidCount - bidMin) / (bidMax - bidMin)
    return 5 + t * 5 + boughtBoost
  }

  const hovered = hoverIndex == null ? null : usable[hoverIndex]

  const tooltipStyle: CSSProperties | undefined =
    hovered == null
      ? undefined
      : {
          // Keep the card inside the plot; prefer right side unless near the edge.
          left: sx(hovered.x) > width * 0.55 ? undefined : Math.min(sx(hovered.x) + 12, width - 220),
          right: sx(hovered.x) > width * 0.55 ? Math.max(width - sx(hovered.x) + 12, 12) : undefined,
          top: Math.max(8, Math.min(sy(hovered.y) - 12, height - 180)),
        }

  return (
    <div className="chart-card chart-card-interactive price-history-card">
      <h3>{title}</h3>
      {undatedCount > 0 && (
        <p className="muted small">
          {undatedCount} sold {undatedCount === 1 ? 'listing has' : 'listings have'} no stored sale
          date, so they stay in the list below and not on the timeline.
        </p>
      )}
      <div className="price-history-plot" onMouseLeave={() => setHoverIndex(null)}>
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="scatter-svg price-history-svg"
          role="img"
          aria-label={title}
        >
          {yTicks.map((tick) => (
            <g key={`y-${tick}`}>
              <line
                x1={pad.left}
                y1={sy(tick)}
                x2={width - pad.right}
                y2={sy(tick)}
                className="chart-grid"
              />
              <text x={pad.left - 8} y={sy(tick) + 3} textAnchor="end" className="chart-axis">
                {formatY(tick)}
              </text>
            </g>
          ))}
          {xTicks.map((tick) => (
            <g key={`x-${tick}`}>
              <line
                x1={sx(tick)}
                y1={pad.top}
                x2={sx(tick)}
                y2={height - pad.bottom}
                className="chart-grid"
              />
              <text
                x={sx(tick)}
                y={height - pad.bottom + 18}
                textAnchor="middle"
                className="chart-axis"
              >
                {formatAxisDate(tick)}
              </text>
            </g>
          ))}
          <line
            x1={pad.left}
            y1={height - pad.bottom}
            x2={width - pad.right}
            y2={height - pad.bottom}
            className="chart-frame"
          />
          <line
            x1={pad.left}
            y1={pad.top}
            x2={pad.left}
            y2={height - pad.bottom}
            className="chart-frame"
          />
          {stats && (
            <>
              <line
                x1={pad.left}
                y1={sy(stats.median)}
                x2={width - pad.right}
                y2={sy(stats.median)}
                className="scatter-median"
              />
              <text
                x={pad.left + 6}
                y={sy(stats.median) - 6}
                className="chart-ref-label"
              >
                {`Median ${formatY(stats.median)}`}
              </text>
              <line
                x1={pad.left}
                y1={sy(stats.mean)}
                x2={width - pad.right}
                y2={sy(stats.mean)}
                className="scatter-mean"
              />
              <text
                x={width - pad.right - 6}
                y={sy(stats.mean) - 6}
                textAnchor="end"
                className="chart-ref-label chart-ref-mean"
              >
                {`Mean ${formatY(stats.mean)}`}
              </text>
            </>
          )}
          {usable.map((point, index) => {
            const bought = point.ownership === 'Bought'
            return (
              <circle
                key={`${point.x}-${point.y}-${index}`}
                cx={sx(point.x)}
                cy={sy(point.y)}
                r={radius(point)}
                fill={bought ? BOUGHT_FILL : color(point.marketplace)}
                opacity={hoverIndex == null || hoverIndex === index ? 0.92 : 0.35}
                stroke={bought ? '#5c4a0a' : '#fff'}
                strokeWidth={bought ? 2 : 1.25}
                className="price-history-point"
                onMouseEnter={() => setHoverIndex(index)}
              />
            )
          })}
          <text x={pad.left} y={height - 8} className="chart-axis">
            Sale date (oldest → newest)
          </text>
          <text
            x={14}
            y={pad.top + 12}
            className="chart-axis"
            transform={`rotate(-90 14 ${pad.top + 48})`}
          >
            Sold for
          </text>
        </svg>
        {hovered && (
          <div className="price-history-tooltip" style={tooltipStyle} role="status">
            <strong>{hovered.completedLabel}</strong>
            {hovered.ownership === 'Bought' ? (
              <span className="muted small">Your purchase (owned)</span>
            ) : null}
            <span>{hovered.displayPriceLabel}</span>
            <span className="muted small">
              {hovered.ownership === 'Bought' ? 'You paid' : 'Original'}{' '}
              {hovered.nativePriceLabel}
            </span>
            <span>
              Media {hovered.mediaCondition || '—'} · Sleeve {hovered.coverCondition || '—'}
            </span>
            <span>
              {hovered.saleType}
              {hovered.saleType === 'Auction' && hovered.bidCount != null
                ? ` · ${hovered.bidCount} bid${hovered.bidCount === 1 ? '' : 's'}`
                : ''}
            </span>
            {hovered.auctionRunLabel ? (
              <span className="muted small">Auction ran {hovered.auctionRunLabel}</span>
            ) : null}
            <span>
              {hovered.marketplace}
              {hovered.seller ? ` · ${hovered.seller}` : ''}
            </span>
            {hovered.title ? <span className="muted small">{hovered.title}</span> : null}
          </div>
        )}
      </div>
      <div className="chart-legend">
        {markets.map((market) => (
          <span key={market} className="legend-item">
            <i style={{ background: color(market) }} />
            {market}
          </span>
        ))}
        {hasBought ? (
          <span className="legend-item">
            <i style={{ background: BOUGHT_FILL }} />
            Your purchase
          </span>
        ) : null}
        {stats && (
          <span className="muted small">
            Min {formatY(stats.min)} · Max {formatY(stats.max)}
          </span>
        )}
      </div>
    </div>
  )
}
