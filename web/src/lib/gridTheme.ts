import { themeQuartz } from 'ag-grid-community'

/** Match Streamlit light + collector_review AG Grid selection CSS. */
export const gridTheme = themeQuartz.withParams({
  backgroundColor: '#ffffff',
  foregroundColor: '#31333f',
  headerBackgroundColor: '#f0f2f6',
  headerTextColor: 'rgba(49, 51, 63, 0.72)',
  oddRowBackgroundColor: '#fafbfc',
  borderColor: 'rgba(49, 51, 63, 0.14)',
  rowHoverColor: 'rgba(37, 99, 235, 0.08)',
  selectedRowBackgroundColor: 'rgba(37, 99, 235, 0.14)',
  accentColor: '#2563eb',
  fontFamily: "'Source Sans 3', 'Source Sans Pro', system-ui, sans-serif",
  fontSize: 14,
  headerFontSize: 13,
  spacing: 6,
})
