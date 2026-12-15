import { Link } from 'react-router-dom'

const TASKS = [
  {
    to: '/collection',
    icon: '💿',
    title: 'My collection',
    description:
      'Shelf, Acquisition, and Spend — bring in eBay, Buyee, and Record City copies, then see landed cost.',
  },
  {
    to: '/',
    icon: '🔎',
    title: 'Review sales',
    description:
      'Search Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat sales and inspect listing details.',
  },
  {
    to: '/refresh',
    icon: '🔄',
    title: 'Update marketplace data',
    description: 'Queue a durable refresh for the marketplaces you track.',
  },
  {
    to: '/match',
    icon: '📥',
    title: 'Match new listings',
    description: 'Work through newly collected listings waiting for a pressing assignment.',
  },
  {
    to: '/artists',
    icon: '🎵',
    title: 'Artists to track',
    description: 'Choose which artists marketplace refreshes search for.',
  },
  {
    to: '/sales-by-pressing',
    icon: '📈',
    title: 'Sales by pressing',
    description: 'Compare completed sales for an exact catalog number across marketplaces.',
  },
  {
    to: '/completeness',
    icon: '✅',
    title: 'Check listing completeness',
    description: 'Compare an assigned auction copy with the expected contents of its pressing.',
  },
  {
    to: '/pressings',
    icon: '💿',
    title: 'Manage pressings',
    description: 'Browse pressing identities, catalog numbers, labels, and matrices.',
  },
] as const

const WORKFLOW_STEPS = [
  {
    number: 1,
    icon: '💿',
    title: 'Bring in',
    description: 'Add eBay, Buyee, and Record City purchases; fill Discogs when ready.',
    to: '/collection',
  },
  {
    number: 2,
    icon: '💸',
    title: 'Spend',
    description: 'On My collection → Spend, filter platforms and read week/month/year lines.',
    to: '/collection',
  },
  {
    number: 3,
    icon: '🔄',
    title: 'Refresh',
    description: 'Pull Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat comps.',
    to: '/refresh',
  },
  {
    number: 4,
    icon: '📥',
    title: 'Match',
    description: 'Connect newly collected listings to exact physical pressings.',
    to: '/match',
  },
  {
    number: 5,
    icon: '🔎',
    title: 'Review',
    description: 'Compare sale history, condition, completeness, and performance.',
    to: '/',
  },
] as const

export default function HomePage() {
  return (
    <div className="page">
      <header className="page-head">
        <h1>Auction ETL</h1>
        <p className="muted">
          Sales desk for collectors and record shops. Completed sales from Yahoo Auctions, Yahoo
          フリマ, eBay, and Gripsweat in one warehouse you control.
        </p>
      </header>

      <div className="home-columns">
        <section>
          <h2>Collectors</h2>
          <p className="muted">
            A sale is one record or a pile. Offers keep the ask and the accepted price. Bulk lots
            stay open until media type, piece count, condition, and verdict are filled.
          </p>
        </section>
        <section>
          <h2>Record shops</h2>
          <p className="muted">
            See what a pressing sold for in its own currency, and which piles are still to count —
            stock and pricing behind the counter, not a second storefront.
          </p>
        </section>
      </div>

      <h2>What do you want to do?</h2>
      <div className="task-grid">
        {TASKS.map((task) => (
          <Link key={`${task.to}-${task.title}`} className="task-card" to={task.to}>
            <strong>
              <span aria-hidden>{task.icon}</span> {task.title}
            </strong>
            <span>{task.description}</span>
          </Link>
        ))}
      </div>

      <h2>Typical workflow</h2>
      <div className="workflow-strip" aria-label="Typical workflow">
        {WORKFLOW_STEPS.map((step) => (
          <Link key={step.number} className="workflow-step" to={step.to}>
            <span className="workflow-step-number" aria-hidden>
              {step.number}
            </span>
            <strong>
              <span aria-hidden>{step.icon}</span> {step.title}
            </strong>
            <span className="muted small">{step.description}</span>
          </Link>
        ))}
      </div>
      <p className="muted small">
        Shelf first, then spend. Refresh comps when needed, then match and review.
      </p>
    </div>
  )
}
