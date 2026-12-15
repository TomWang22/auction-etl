const ROWS = [
  {
    marketplace: 'Yahoo Auctions',
    modality: 'HTTPS search → __NEXT_DATA__',
    auth: 'None',
    notes: 'Headed Chrome only if WAF blocks',
  },
  {
    marketplace: 'Yahoo フリマ',
    modality: 'HTTPS search → __NEXT_DATA__',
    auth: 'None',
    notes: 'Sold search; pin sort=endTime',
  },
  {
    marketplace: 'eBay',
    modality: 'Headed Chrome sold search',
    auth: 'Session / profile',
    notes: 'Unchanged owner browser path',
  },
  {
    marketplace: 'Gripsweat',
    modality: 'HTTPS search',
    auth: 'None',
    notes: 'Known-page stop on refresh',
  },
  {
    marketplace: 'Buyee',
    modality: 'Legacy / retired from refresh',
    auth: '—',
    notes: 'History only; Japan comps use Yahoo',
  },
] as const

export default function ScrapingModalityLegend({
  caption = 'How each feed is scraped — counts are above; modality is here.',
}: {
  caption?: string
}) {
  return (
    <div className="scrape-legend">
      <p className="muted small">{caption}</p>
      <div className="scrape-legend-table" role="table" aria-label="Scraping modality">
        <div className="scrape-legend-row head" role="row">
          <span role="columnheader">Marketplace</span>
          <span role="columnheader">Modality</span>
          <span role="columnheader">Auth</span>
          <span role="columnheader">Notes</span>
        </div>
        {ROWS.map((row) => (
          <div key={row.marketplace} className="scrape-legend-row" role="row">
            <span role="cell">
              <strong>{row.marketplace}</strong>
            </span>
            <span role="cell">{row.modality}</span>
            <span role="cell">{row.auth}</span>
            <span role="cell" className="muted">
              {row.notes}
            </span>
          </div>
        ))}
      </div>
    </div>
  )
}
