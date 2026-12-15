import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import DataGrid from '../components/DataGrid'
import { fetchJson } from '../lib/api'
import type { Row } from '../lib/api'
import { extractRows, formatCell } from '../lib/rows'
import type { ColDef, ICellRendererParams } from 'ag-grid-community'

const MARKETPLACES = ['ebay', 'gripsweat', 'yahoo_auction', 'yahoo_fleamarket'] as const

export default function ArtistsPage() {
  const [rows, setRows] = useState<Row[]>([])
  const [labels, setLabels] = useState<Record<string, string>>({})
  const [name, setName] = useState('')
  const [markets, setMarkets] = useState<string[]>([...MARKETPLACES])
  const [error, setError] = useState<string | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  async function load() {
    setLoading(true)
    setError(null)
    try {
      const payload = await fetchJson<Row>('/api/artists')
      setRows(extractRows(payload).rows)
      const map = payload.marketplace_labels
      if (map && typeof map === 'object') setLabels(map as Record<string, string>)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
  }, [])

  async function addArtist(e: FormEvent) {
    e.preventDefault()
    if (!name.trim()) return
    setStatus(null)
    setError(null)
    try {
      await fetchJson('/api/artists', {
        method: 'POST',
        body: JSON.stringify({ name: name.trim(), marketplaces: markets }),
      })
      setName('')
      setStatus('Artist saved')
      await load()
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function toggleEnabled(artistId: string, enabled: boolean) {
    setError(null)
    try {
      await fetchJson(`/api/artists/${encodeURIComponent(artistId)}/enabled`, {
        method: 'PATCH',
        body: JSON.stringify({ enabled }),
      })
      await load()
    } catch (err) {
      setError((err as Error).message)
    }
  }

  async function remove(artistId: string) {
    if (!window.confirm('Remove this tracked artist?')) return
    setError(null)
    try {
      await fetchJson(`/api/artists/${encodeURIComponent(artistId)}`, { method: 'DELETE' })
      await load()
    } catch (err) {
      setError((err as Error).message)
    }
  }

  const metrics = useMemo(() => {
    const active = rows.filter((row) => Boolean(row.enabled))
    let marketplaceSearches = 0
    for (const row of active) {
      const markets = Array.isArray(row.marketplaces) ? row.marketplaces : []
      marketplaceSearches += markets.length
    }
    return {
      artists: rows.length,
      active: active.length,
      marketplaceSearches,
    }
  }, [rows])

  const columns: ColDef[] = [
    { field: 'name', headerName: 'Artist', width: 200 },
    {
      field: 'enabled',
      headerName: 'Enabled',
      width: 110,
      cellRenderer: (p: ICellRendererParams<Row>) => (
        <input
          type="checkbox"
          checked={Boolean(p.value)}
          onChange={(e) => p.data?.id && void toggleEnabled(String(p.data.id), e.target.checked)}
        />
      ),
    },
    {
      field: 'marketplace_labels',
      headerName: 'Marketplaces',
      width: 280,
      valueFormatter: (p) => (Array.isArray(p.value) ? p.value.join(', ') : formatCell(p.value)),
    },
    {
      field: 'search_links',
      headerName: 'Search',
      flex: 1,
      minWidth: 280,
      cellRenderer: (p: ICellRendererParams<Row>) => {
        const links = p.value
        if (!links || typeof links !== 'object') return null
        return (
          <span className="link-row">
            {Object.entries(links as Record<string, string>).map(([key, href]) => (
              <a key={key} href={href} target="_blank" rel="noreferrer">
                {labels[key] || key} ↗
              </a>
            ))}
          </span>
        )
      },
    },
    {
      field: 'id',
      headerName: '',
      width: 100,
      cellRenderer: (p: ICellRendererParams<Row>) => (
        <button className="btn" type="button" onClick={() => p.value && void remove(String(p.value))}>
          Remove
        </button>
      ),
    },
  ]

  return (
    <div className="page">
      <header className="page-head">
        <h1>Artists to track</h1>
        <p className="muted">
          Artists marketplace refreshes search for. Enable platforms and open live search links.
        </p>
      </header>

      <div className="stat-row">
        <div className="stat-chip">
          <span className="muted small">Artists</span>
          <strong>{metrics.artists.toLocaleString()}</strong>
        </div>
        <div className="stat-chip">
          <span className="muted small">Active</span>
          <strong>{metrics.active.toLocaleString()}</strong>
        </div>
        <div className="stat-chip">
          <span className="muted small">Marketplace searches</span>
          <strong>{metrics.marketplaceSearches.toLocaleString()}</strong>
        </div>
      </div>

      <form className="toolbar" onSubmit={addArtist}>
        <input
          type="text"
          placeholder="Artist name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          style={{ width: 240 }}
        />
        <div className="chip-row">
          {MARKETPLACES.map((key) => (
            <label key={key} className="chip">
              <input
                type="checkbox"
                checked={markets.includes(key)}
                onChange={(e) =>
                  setMarkets((prev) =>
                    e.target.checked ? [...prev, key] : prev.filter((m) => m !== key),
                  )
                }
              />
              {labels[key] || key}
            </label>
          ))}
        </div>
        <button className="btn primary" type="submit">
          Add / update
        </button>
        <div className="spacer" />
        <span className="muted small">{loading ? 'Loading…' : `${rows.length} artist(s)`}</span>
      </form>

      {error && <p className="error">{error}</p>}
      {status && <p className="ok">{status}</p>}
      <DataGrid rows={rows} columns={columns} height="calc(100vh - 260px)" />
    </div>
  )
}
