import type { ICellRendererParams } from 'ag-grid-community'
import type { Row } from '../lib/api'

/** AG Grid React renderer — shows a real thumbnail, not escaped HTML. */
export default function ThumbCell(params: ICellRendererParams<Row>) {
  const url = params.value
  if (!url || typeof url !== 'string') return null
  return (
    <img
      src={url}
      alt=""
      width={44}
      height={44}
      style={{ objectFit: 'cover', borderRadius: 4, display: 'block' }}
      referrerPolicy="no-referrer"
    />
  )
}
