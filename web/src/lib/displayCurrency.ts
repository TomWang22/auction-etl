/** Shared USD / JPY display preference for Review and Sales by pressing. */

export type DisplayCurrency = 'USD' | 'JPY'

const STORAGE_KEY = 'auction-etl.display-currency'

export function readDisplayCurrency(fallback: DisplayCurrency = 'USD'): DisplayCurrency {
  try {
    const raw = String(localStorage.getItem(STORAGE_KEY) || '')
      .trim()
      .toUpperCase()
    if (raw === 'USD' || raw === 'JPY') return raw
  } catch {
    /* private mode / SSR */
  }
  return fallback
}

export function writeDisplayCurrency(currency: DisplayCurrency): void {
  try {
    localStorage.setItem(STORAGE_KEY, currency)
  } catch {
    /* ignore */
  }
}

export function formatMoney(amount: unknown, currencyCode: unknown): string {
  const code = String(currencyCode || '').trim().toUpperCase() || '—'
  const n = typeof amount === 'number' ? amount : Number(amount)
  if (!Number.isFinite(n)) return '—'
  if (code === 'JPY') return `¥${Math.round(n).toLocaleString()}`
  if (code === 'USD') return `$${n.toFixed(2)}`
  return `${n.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${code}`
}

/** Native sale amount from a review / sale row. */
export function nativeAmount(
  row: Record<string, unknown>,
  kind: 'start' | 'sale' | 'tax' | 'total',
): number | null {
  const localKey =
    kind === 'start'
      ? ['start_price', 'starting_local']
      : kind === 'sale'
        ? ['final_price', 'hammer_local']
        : kind === 'tax'
          ? ['tax_amount', 'tax_local']
          : ['gross_price', 'total_local']
  for (const key of localKey) {
    const n = Number(row[key])
    if (Number.isFinite(n)) return n
  }
  return null
}

/** USD amount from a review / sale row. */
export function usdAmount(
  row: Record<string, unknown>,
  kind: 'start' | 'sale' | 'tax' | 'total',
): number | null {
  const usdKey =
    kind === 'start'
      ? ['start_price_usd']
      : kind === 'sale'
        ? ['final_price_usd', 'hammer_usd']
        : kind === 'tax'
          ? ['tax_usd', 'tax_usd_display']
          : ['gross_price_usd', 'total_usd']
  for (const key of usdKey) {
    const n = Number(row[key])
    if (Number.isFinite(n)) return n
  }
  const native = nativeAmount(row, kind)
  const rate = Number(row.fx_rate_to_usd)
  if (native != null && Number.isFinite(rate) && rate > 0) return native * rate
  return null
}

export function rowCurrency(row: Record<string, unknown>): string {
  const code = String(row.currency || row.currency_display || '')
    .trim()
    .toUpperCase()
  return code || 'USD'
}

/**
 * Amount in the chosen display currency.
 * Always prefers stored native + FX over inventing numbers.
 */
export function amountInDisplayCurrency(
  row: Record<string, unknown>,
  kind: 'start' | 'sale' | 'tax' | 'total',
  display: DisplayCurrency,
): number | null {
  const code = rowCurrency(row)
  const native = nativeAmount(row, kind)
  const usd = usdAmount(row, kind)
  const rate = Number(row.fx_rate_to_usd)

  if (display === 'USD') {
    if (code === 'USD' && native != null) return native
    if (usd != null) return usd
    if (native != null && Number.isFinite(rate) && rate > 0) return native * rate
    return null
  }

  // JPY display
  if (code === 'JPY' && native != null) return native
  if (usd != null && Number.isFinite(rate) && rate > 0) return usd / rate
  if (code === 'USD' && native != null && Number.isFinite(rate) && rate > 0) {
    return native / rate
  }
  return null
}
