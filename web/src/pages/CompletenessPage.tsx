import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import type { ColDef } from 'ag-grid-community'
import { Link } from 'react-router-dom'
import DataGrid from '../components/DataGrid'
import Tabs from '../components/Tabs'
import { fetchJson, qs } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'

const columns: ColDef[] = [
  { field: 'marketplace', headerName: 'Marketplace', width: 130 },
  { field: 'listing_id', headerName: 'Listing', width: 140 },
  { field: 'title', headerName: 'Title', width: 280, tooltipValueGetter: (p) => formatCell(p.value) },
  {
    field: 'display_artist',
    headerName: 'Artist',
    width: 160,
    valueGetter: (p) => p.data?.display_artist || p.data?.artist || '',
  },
  { field: 'catalog_number', headerName: 'Catalog #', width: 130 },
  { field: 'media_type', headerName: 'Media', width: 90 },
  { field: 'pressing_id', headerName: 'Pressing', width: 100 },
]

const EVAL_TABS = [
  { id: 'missing', label: 'Missing' },
  { id: 'shortfalls', label: 'Quantity shortfalls' },
  { id: 'unverified', label: 'Unverified' },
  { id: 'contradictions', label: 'Contradictions' },
  { id: 'damage', label: 'Damage' },
  { id: 'record', label: 'Evaluation record' },
] as const

type EvalTab = (typeof EVAL_TABS)[number]['id']

function asRows(value: unknown): Row[] {
  if (!Array.isArray(value)) return []
  return value.filter((row): row is Row => row != null && typeof row === 'object')
}

export default function CompletenessPage() {
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [total, setTotal] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [selected, setSelected] = useState<{ marketplace: string; listingId: string } | null>(null)
  const [evaluation, setEvaluation] = useState<Row | null>(null)
  const [evalError, setEvalError] = useState<string | null>(null)
  const [evalLoading, setEvalLoading] = useState(false)
  const [evalTab, setEvalTab] = useState<EvalTab>('missing')

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchJson(`/api/library/completeness/listings${qs({ q: query, limit: 500 })}`)
      .then((payload) => {
        if (cancelled) return
        const extracted = extractRows(payload)
        setRows(extracted.rows)
        setTotal(Number((payload as Row).total ?? extracted.rows.length))
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
  }, [query])

  useEffect(() => {
    if (!selected) {
      setEvaluation(null)
      return
    }
    let cancelled = false
    setEvalLoading(true)
    setEvalError(null)
    fetchJson<Row>(
      `/api/library/completeness/evaluate${qs({
        marketplace: selected.marketplace,
        listing_id: selected.listingId,
      })}`,
    )
      .then((payload) => {
        if (!cancelled) setEvaluation(payload)
      })
      .catch((e: Error) => {
        if (!cancelled) {
          setEvaluation(null)
          setEvalError(e.message)
        }
      })
      .finally(() => {
        if (!cancelled) setEvalLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [selected])

  function onSearch(e: FormEvent) {
    e.preventDefault()
    setQuery(q.trim())
  }

  const detailRows =
    evalTab === 'missing'
      ? asRows(evaluation?.missing_components)
      : evalTab === 'shortfalls'
        ? asRows(evaluation?.quantity_shortfalls)
        : evalTab === 'unverified'
          ? asRows(evaluation?.unverified_components)
          : evalTab === 'contradictions'
            ? asRows(evaluation?.contradictory_components)
            : evalTab === 'damage'
              ? asRows(evaluation?.damaged_components)
              : []

  return (
    <div className="page">
      <header className="page-head">
        <h1>Check listing completeness</h1>
        <p className="muted">
          Assigned auction copies — select one to evaluate against the expected contents of its
          pressing.
        </p>
      </header>

      <form className="toolbar" onSubmit={onSearch}>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search title, artist, catalog #…"
          aria-label="Search assigned listings"
        />
        <button className="btn primary" type="submit">
          Search
        </button>
        <span className="muted small">{loading ? 'Loading…' : `${total} assigned`}</span>
      </form>

      {error && <p className="error">{error}</p>}
      <DataGrid
        rows={rows}
        columns={columns}
        height={selected ? 280 : 560}
        onRowClick={(row) => {
          if (row.marketplace != null && row.listing_id != null) {
            setSelected({
              marketplace: String(row.marketplace),
              listingId: String(row.listing_id),
            })
            setEvalTab('missing')
          }
        }}
      />

      {selected && (
        <section className="refresh-status">
          <div className="refresh-status-head">
            <h2>
              {selected.marketplace} · {selected.listingId}
            </h2>
            <button className="btn" type="button" onClick={() => setSelected(null)}>
              Close
            </button>
          </div>
          {evalLoading && <p className="muted small">Evaluating…</p>}
          {evalError && <p className="error">{evalError}</p>}
          {evaluation && (
            <>
              <div className="stat-row">
                <div className="stat-chip">
                  <span className="muted small">Status</span>
                  <strong>{String(evaluation.status || '—')}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Pressing</span>
                  <strong>{String(evaluation.pressing_id ?? '—')}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Media</span>
                  <strong>{String(evaluation.media_type || '—')}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Required units</span>
                  <strong>{Number(evaluation.required_unit_count || 0)}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Verified units</span>
                  <strong>{Number(evaluation.satisfied_unit_count || 0)}</strong>
                </div>
                <div className="stat-chip">
                  <span className="muted small">Ratio</span>
                  <strong>{String(evaluation.completeness_ratio ?? '—')}</strong>
                </div>
              </div>
              {String(evaluation.status) === 'NO_VERIFIED_REFERENCE' && (
                <div className="status-banner tone-warn">
                  Pressing {String(evaluation.pressing_id)} is assigned, but Completeness Reference
                  has no REQUIRED or NOT_INCLUDED rows for it.{' '}
                  {evaluation.pressing_id != null && (
                    <Link to={`/pressing-contents?pressing_id=${Number(evaluation.pressing_id)}`}>
                      Open Completeness Reference
                    </Link>
                  )}
                </div>
              )}
              <p>{String(evaluation.explanation || '')}</p>
              <p className="muted small">
                Damage is reported separately from structural completeness. A structurally complete
                copy may still have documented damage. Use Collector analytics → Components for
                listing observations; use{' '}
                {evaluation.pressing_id != null ? (
                  <Link to={`/pressing-contents?pressing_id=${Number(evaluation.pressing_id)}`}>
                    Completeness Reference
                  </Link>
                ) : (
                  <Link to="/pressing-contents">Completeness Reference</Link>
                )}{' '}
                to edit the exact-pressing master.
              </p>
              <Tabs
                tabs={[...EVAL_TABS]}
                active={evalTab}
                onChange={(id) => setEvalTab(id as EvalTab)}
              />
              {evalTab === 'record' ? (
                <pre className="eval-json">{JSON.stringify(evaluation, null, 2)}</pre>
              ) : (
                <DataGrid rows={detailRows} height={240} />
              )}
              <p className="muted small" style={{ marginTop: '0.75rem' }}>
                <Link to="/completeness-history">Open immutable completeness history</Link>
              </p>
            </>
          )}
        </section>
      )}
    </div>
  )
}
