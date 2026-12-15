import { useMemo } from 'react'
import { AgGridReact } from 'ag-grid-react'
import type { ColDef, RowClickedEvent } from 'ag-grid-community'
import type { Row } from '../lib/api'
import { columnsFor } from '../lib/rows'
import { gridTheme } from '../lib/gridTheme'

interface Props {
  rows: Row[]
  columns?: ColDef[]
  height?: number | string
  onRowClick?: (row: Row) => void
}

const defaultColDef: ColDef = { sortable: true, filter: true, resizable: true, minWidth: 90 }

export default function DataGrid({ rows, columns, height = 480, onRowClick }: Props) {
  const colDefs = useMemo(() => columns ?? columnsFor(rows), [columns, rows])
  return (
    <div className="grid-wrap" style={{ height }}>
      <AgGridReact<Row>
        theme={gridTheme}
        rowData={rows}
        columnDefs={colDefs}
        defaultColDef={defaultColDef}
        tooltipShowDelay={400}
        onRowClicked={onRowClick ? (e: RowClickedEvent<Row>) => e.data && onRowClick(e.data) : undefined}
        rowSelection={onRowClick ? { mode: 'singleRow', checkboxes: false, enableClickSelection: true } : undefined}
        overlayNoRowsTemplate="No rows"
      />
    </div>
  )
}
