import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { formatCell } from '../lib/rows'

const TABS = [
  { id: 'pressing', label: 'Pressing' },
  { id: 'components', label: 'Components' },
  { id: 'condition', label: 'Condition' },
  { id: 'behavior', label: 'Auction behavior' },
  { id: 'scores', label: 'Scores and damage' },
] as const

type TabId = (typeof TABS)[number]['id']

type Props = {
  marketplace: string
  listingId: string
}

export default function InsightsCurator({ marketplace, listingId }: Props) {
  const [tab, setTab] = useState<TabId>('condition')
  const [payload, setPayload] = useState<Row | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const [mediaGrade, setMediaGrade] = useState('')
  const [coverGrade, setCoverGrade] = useState('')
  const [sourceMedia, setSourceMedia] = useState('')
  const [sourceCover, setSourceCover] = useState('')
  const [conditionNotes, setConditionNotes] = useState('')

  const [bidderState, setBidderState] = useState('')
  const [bidderCount, setBidderCount] = useState('')
  const [closingMinutes, setClosingMinutes] = useState('')
  const [behaviorNotes, setBehaviorNotes] = useState('')

  const [priceBasis, setPriceBasis] = useState('GROSS')
  const [completenessFactor, setCompletenessFactor] = useState('')
  const [conditionFactor, setConditionFactor] = useState('')
  const [titleScore, setTitleScore] = useState('')
  const [marketScore, setMarketScore] = useState('')
  const [analysisNotes, setAnalysisNotes] = useState('')

  async function load() {
    setError(null)
    const next = await fetchJson<Row>(
      `/api/review/listings/${encodeURIComponent(marketplace)}/${encodeURIComponent(listingId)}/insights`,
    )
    setPayload(next)
    const condition = (next.condition || {}) as Row
    setMediaGrade(String(condition.media_grade_code || ''))
    setCoverGrade(String(condition.cover_grade_code || ''))
    setSourceMedia(String(condition.source_media_condition || ''))
    setSourceCover(String(condition.source_cover_condition || ''))
    setConditionNotes(String(condition.notes || ''))

    const behavior = (next.behavior || {}) as Row
    setBidderState(String(behavior.distinct_bidder_state || ''))
    setBidderCount(
      behavior.distinct_bidder_count == null ? '' : String(behavior.distinct_bidder_count),
    )
    setClosingMinutes(
      behavior.closing_window_minutes == null ? '' : String(behavior.closing_window_minutes),
    )
    setBehaviorNotes(String(behavior.notes || ''))

    const analysis = (next.analysis || {}) as Row
    setPriceBasis(String(analysis.price_basis || 'GROSS'))
    setCompletenessFactor(
      analysis.completeness_market_factor == null
        ? ''
        : String(analysis.completeness_market_factor),
    )
    setConditionFactor(
      analysis.condition_factor_override == null
        ? ''
        : String(analysis.condition_factor_override),
    )
    setTitleScore(
      analysis.title_strength_score == null ? '' : String(analysis.title_strength_score),
    )
    setMarketScore(
      analysis.market_context_score == null ? '' : String(analysis.market_context_score),
    )
    setAnalysisNotes(String(analysis.notes || ''))
  }

  useEffect(() => {
    let cancelled = false
    setPayload(null)
    setStatus(null)
    load().catch((e: Error) => {
      if (!cancelled) setError(e.message)
    })
    return () => {
      cancelled = true
    }
  }, [marketplace, listingId])

  const grades = Array.isArray(payload?.condition_grades)
    ? (payload?.condition_grades as Row[])
    : []
  const gradeCodes = ['', ...grades.map((row) => String(row.code || '')).filter(Boolean)]
  const pressingId = Number(payload?.pressing_id || 0) || null
  const scores = (payload?.scores || {}) as Row
  const assignment = (payload?.assignment || {}) as Row

  async function saveCondition() {
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      await fetchJson(
        `/api/review/listings/${encodeURIComponent(marketplace)}/${encodeURIComponent(listingId)}/insights/condition`,
        {
          method: 'POST',
          body: JSON.stringify({
            media_grade_code: mediaGrade || null,
            cover_grade_code: coverGrade || null,
            source_media_condition: sourceMedia || null,
            source_cover_condition: sourceCover || null,
            notes: conditionNotes || null,
          }),
        },
      )
      setStatus('Condition saved.')
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Condition save failed')
    } finally {
      setBusy(false)
    }
  }

  async function saveBehavior() {
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      await fetchJson(
        `/api/review/listings/${encodeURIComponent(marketplace)}/${encodeURIComponent(listingId)}/insights/behavior`,
        {
          method: 'POST',
          body: JSON.stringify({
            distinct_bidder_state: bidderState || null,
            distinct_bidder_count: bidderCount.trim() ? Number(bidderCount) : null,
            closing_window_minutes: closingMinutes.trim() ? Number(closingMinutes) : null,
            notes: behaviorNotes || null,
          }),
        },
      )
      setStatus('Auction behavior saved.')
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Behavior save failed')
    } finally {
      setBusy(false)
    }
  }

  async function saveAnalysis() {
    setBusy(true)
    setError(null)
    setStatus(null)
    try {
      await fetchJson(
        `/api/review/listings/${encodeURIComponent(marketplace)}/${encodeURIComponent(listingId)}/insights/analysis`,
        {
          method: 'POST',
          body: JSON.stringify({
            price_basis: priceBasis || 'GROSS',
            completeness_market_factor: completenessFactor.trim() || null,
            condition_factor_override: conditionFactor.trim() || null,
            title_strength_score: titleScore.trim() || null,
            market_context_score: marketScore.trim() || null,
            notes: analysisNotes || null,
          }),
        },
      )
      setStatus('Analysis inputs saved.')
      await load()
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Analysis save failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="refresh-status" style={{ marginBottom: '0.75rem' }}>
      <div className="refresh-status-head">
        <h2>
          Insights curator · {marketplace}/{listingId}
        </h2>
        <p className="muted small">
          Condition, auction behavior, and score inputs write here. Pressing identity / edition
          edits stay in the bottom dock; completeness reference opens in Pressing contents.
        </p>
      </div>

      <div className="pill-row" role="tablist" aria-label="Insights curator tabs">
        {TABS.map((item) => (
          <button
            key={item.id}
            type="button"
            className={tab === item.id ? 'pill active' : 'pill'}
            onClick={() => setTab(item.id)}
          >
            {item.label}
          </button>
        ))}
      </div>

      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}

      {tab === 'pressing' && (
        <div>
          <p className="muted small">
            Use the bottom Review editor for Discogs lookup, catalog, region, media, and edition /
            completeness fields.
          </p>
          {assignment && Object.keys(assignment).length > 0 && (
            <div className="stat-row">
              <div className="stat-chip">
                <span className="muted small">Pressing</span>
                <strong>{formatCell(assignment.pressing_id)}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">Catalog</span>
                <strong>{formatCell(assignment.catalog_number)}</strong>
              </div>
              <div className="stat-chip">
                <span className="muted small">Variant</span>
                <strong>{formatCell(assignment.pressing_variant_label)}</strong>
              </div>
            </div>
          )}
        </div>
      )}

      {tab === 'components' && (
        <div>
          <p className="muted small">
            Shared pressing completeness reference is edited on Completeness Reference — not as
            listing-only observations.
          </p>
          {pressingId ? (
            <Link className="btn" to={`/pressing-contents?pressing_id=${pressingId}`}>
              Open pressing #{pressingId} contents
            </Link>
          ) : (
            <p className="muted small">Assign a pressing first (Pressing tab / bottom dock).</p>
          )}
        </div>
      )}

      {tab === 'condition' && (
        <div className="toolbar" style={{ flexWrap: 'wrap', gap: '0.55rem' }}>
          <label className="field">
            <span>Media grade</span>
            <select value={mediaGrade} onChange={(e) => setMediaGrade(e.target.value)}>
              {gradeCodes.map((code) => (
                <option key={code || 'empty'} value={code}>
                  {code || 'Unset'}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Cover grade</span>
            <select value={coverGrade} onChange={(e) => setCoverGrade(e.target.value)}>
              {gradeCodes.map((code) => (
                <option key={code || 'empty'} value={code}>
                  {code || 'Unset'}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Source media</span>
            <input value={sourceMedia} onChange={(e) => setSourceMedia(e.target.value)} />
          </label>
          <label className="field">
            <span>Source cover</span>
            <input value={sourceCover} onChange={(e) => setSourceCover(e.target.value)} />
          </label>
          <label className="field">
            <span>Notes</span>
            <input value={conditionNotes} onChange={(e) => setConditionNotes(e.target.value)} />
          </label>
          <button
            type="button"
            className="btn primary"
            disabled={busy}
            onClick={() => void saveCondition()}
          >
            Save condition
          </button>
        </div>
      )}

      {tab === 'behavior' && (
        <div className="toolbar" style={{ flexWrap: 'wrap', gap: '0.55rem' }}>
          <label className="field">
            <span>Bidder state</span>
            <select value={bidderState || 'UNAVAILABLE'} onChange={(e) => setBidderState(e.target.value)}>
              {['UNAVAILABLE', 'OBSERVED', 'MANUAL', 'NOT_EXPOSED', 'ESTIMATED'].map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Distinct bidders</span>
            <input value={bidderCount} onChange={(e) => setBidderCount(e.target.value)} />
          </label>
          <label className="field">
            <span>Closing window (min)</span>
            <input value={closingMinutes} onChange={(e) => setClosingMinutes(e.target.value)} />
          </label>
          <label className="field">
            <span>Notes</span>
            <input value={behaviorNotes} onChange={(e) => setBehaviorNotes(e.target.value)} />
          </label>
          <button
            type="button"
            className="btn primary"
            disabled={busy}
            onClick={() => void saveBehavior()}
          >
            Save behavior
          </button>
        </div>
      )}

      {tab === 'scores' && (
        <>
          <div className="stat-row">
            <div className="stat-chip">
              <span className="muted small">Title strength</span>
              <strong>{formatCell(scores.title_strength_score)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Completeness</span>
              <strong>{formatCell(scores.completeness_score)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Condition</span>
              <strong>{formatCell(scores.condition_score)}</strong>
            </div>
            <div className="stat-chip">
              <span className="muted small">Emotional damage</span>
              <strong>{formatCell(scores.emotional_damage_score)}</strong>
            </div>
          </div>
          <div className="toolbar" style={{ flexWrap: 'wrap', gap: '0.55rem' }}>
            <label className="field">
              <span>Price basis</span>
              <select value={priceBasis} onChange={(e) => setPriceBasis(e.target.value)}>
                {['GROSS', 'HAMMER', 'LANDED'].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Completeness factor</span>
              <input
                value={completenessFactor}
                onChange={(e) => setCompletenessFactor(e.target.value)}
              />
            </label>
            <label className="field">
              <span>Condition factor</span>
              <input value={conditionFactor} onChange={(e) => setConditionFactor(e.target.value)} />
            </label>
            <label className="field">
              <span>Title score</span>
              <input value={titleScore} onChange={(e) => setTitleScore(e.target.value)} />
            </label>
            <label className="field">
              <span>Market score</span>
              <input value={marketScore} onChange={(e) => setMarketScore(e.target.value)} />
            </label>
            <label className="field">
              <span>Notes</span>
              <input value={analysisNotes} onChange={(e) => setAnalysisNotes(e.target.value)} />
            </label>
            <button
              type="button"
              className="btn primary"
              disabled={busy}
              onClick={() => void saveAnalysis()}
            >
              Save analysis inputs
            </button>
          </div>
        </>
      )}
    </section>
  )
}
