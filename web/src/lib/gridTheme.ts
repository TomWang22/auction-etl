import { themeQuartz } from 'ag-grid-community'

/** Match Streamlit light + collector_review AG Grid selection CSS. */
export const gridTheme = themeQuartz.withParams({
  backgroundColor: '#ffffff',
  foregroundColor: '#31333f',
  headerBackgroundColor: '#f7f8fb',
  headerTextColor: 'rgba(49, 51, 63, 0.68)',
  oddRowBackgroundColor: '#fcfcfd',
  borderColor: 'rgba(49, 51, 63, 0.1)',
  rowHoverColor: 'rgba(37, 99, 235, 0.06)',
  selectedRowBackgroundColor: 'rgba(37, 99, 235, 0.12)',
  accentColor: '#2563eb',
  fontFamily: "'Source Sans 3', 'Source Sans Pro', system-ui, sans-serif",
  fontSize: 13.5,
  headerFontSize: 12.5,
  spacing: 8,
  rowHeight: 52,
  headerHeight: 40,
})
