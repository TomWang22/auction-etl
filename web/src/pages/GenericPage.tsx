import DataView from '../components/DataView'
import { useApi } from '../components/useApi'
import type { Row } from '../lib/api'

export default function GenericPage({
  slug,
  fallbackTitle,
}: {
  slug: string
  fallbackTitle: string
}) {
  const { data, error, loading } = useApi<Row>(`/api/pages/${encodeURIComponent(slug)}`)
  const title = typeof data?.title === 'string' ? data.title : fallbackTitle
  const description = typeof data?.description === 'string' ? data.description : null

  return (
    <div className="page">
      <header className="page-head">
        <h1>{title}</h1>
        {description && <p className="muted">{description}</p>}
      </header>
      {loading && <p className="muted">Loading…</p>}
      {error && <p className="error">{error}</p>}
      {data && <DataView payload={data} />}
    </div>
  )
}
