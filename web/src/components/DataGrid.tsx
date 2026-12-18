import { useEffect, useMemo, useRef } from 'react'
import { AgGridReact } from 'ag-grid-react'
import type { ColDef, GridApi, IRowNode, RowClickedEvent, RowClassRules } from 'ag-grid-community'
import type { Row } from '../lib/api'
import { columnsFor } from '../lib/rows'
import { gridTheme } from '../lib/gridTheme'

interface Props {
  rows: Row[]
  columns?: ColDef[]
  height?: number | string
  rowHeight?: number
  onRowClick?: (row: Row) => void
  getRowId?: (row: Row) => string
  selectedRowId?: string | null
}

const defaultColDef: ColDef = { sortable: true, filter: true, resizable: true, minWidth: 90 }

export default function DataGrid({
  rows,
  columns,
  height = 480,
  rowHeight,
  onRowClick,
  getRowId,
  selectedRowId,
}: Props) {
  const colDefs = useMemo(() => columns ?? columnsFor(rows), [columns, rows])
  const apiRef = useRef<GridApi<Row> | null>(null)
  const selectedRowIdRef = useRef(selectedRowId)
  selectedRowIdRef.current = selectedRowId
  const getRowIdRef = useRef(getRowId)
  getRowIdRef.current = getRowId

  const rowClassRules = useMemo<RowClassRules<Row>>(
    () => ({
      'review-row-current': (params) => {
        const idFn = getRowIdRef.current
        const current = selectedRowIdRef.current
        if (!idFn || !current || !params.data) return false
        return idFn(params.data) === current
      },
    }),
    [],
  )

  useEffect(() => {
    const api = apiRef.current
    if (!api) return

    let matchedNode: IRowNode<Row> | null = null
    api.forEachNode((node) => {
      if (!node.data || !getRowId) {
        node.setSelected(false, false)
        return
      }
      const id = getRowId(node.data)
      const selected = Boolean(selectedRowId) && id === selectedRowId
      node.setSelected(selected, false)
      if (selected) matchedNode = node
    })
    api.redrawRows()

    // Assignment inside forEachNode is invisible to control-flow analysis.
    const node = matchedNode as IRowNode<Row> | null
    if (!node) return
    // No position: already-visible rows stay put; off-screen rows scroll into view.
    api.ensureNodeVisible(node)
  }, [getRowId, rows, selectedRowId])

  return (
    <div className="grid-wrap" style={{ height }}>
      <AgGridReact<Row>
        theme={gridTheme}
        rowData={rows}
        columnDefs={colDefs}
        defaultColDef={defaultColDef}
        rowHeight={rowHeight}
        tooltipShowDelay={400}
        getRowId={
          getRowId
            ? (params) => (params.data ? getRowId(params.data) : '')
            : undefined
        }
        rowClassRules={rowClassRules}
        onGridReady={(event) => {
          apiRef.current = event.api
        }}
        onRowClicked={onRowClick ? (e: RowClickedEvent<Row>) => e.data && onRowClick(e.data) : undefined}
        rowSelection={onRowClick ? { mode: 'singleRow', checkboxes: false, enableClickSelection: true } : undefined}
        overlayNoRowsTemplate="No rows"
      />
    </div>
  )
}
