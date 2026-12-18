import { Link } from 'react-router-dom'

/** Three collector doors — same routes as Start here in the sidenav. */
const PRIMARY_DOORS = [
  {
    to: '/collection',
    icon: '💿',
    title: 'My records',
    description:
      'Copies you bought (owned). Bring in eBay, Buyee, and Record City bills, match Discogs, fill condition, see spend.',
  },
  {
    to: '/sales-by-pressing',
    icon: '📈',
    title: 'Market prices',
    description:
      'What your copies (and others) sold for across shops — including what you paid when you own that sale.',
  },
  {
    to: '/refresh',
    icon: '🔄',
    title: 'Keep data fresh',
    description:
      'Freshen marketplace sales (Yahoo / eBay / Gripsweat) — not your personal bills. Bring those in under My records.',
  },
] as const

/** Staff / power tools — still one click away, not the front door. */
const MORE_TOOLS = [
  {
    to: '/',
    icon: '🔎',
    title: 'Review marketplace sales',
    description: 'Browse and edit individual listings in the full sales grid.',
  },
  {
    to: '/artists',
    icon: '🎵',
    title: 'Artists to track',
    description: 'Choose which artists refreshes search for.',
  },
  {
    to: '/match',
    icon: '📥',
    title: 'Match new listings',
    description: 'Assignment queue for newly collected listings (Advanced).',
  },
  {
    to: '/completeness',
    icon: '✅',
    title: 'Check listing completeness',
    description: 'Compare a listing to the expected contents of its pressing (Advanced).',
  },
  {
    to: '/pressings',
    icon: '💿',
    title: 'Manage pressings',
    description: 'Pressing library — catalog numbers, labels, matrices (Advanced).',
  },
] as const

export default function HomePage() {
  return (
    <div className="page">
      <header className="page-head">
        <h1>My collection desk</h1>
        <p className="muted">
          For collectors and record shops — your buys, market comps, and fresher sales data.
          Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat in one place.
        </p>
        <p className="muted small" style={{ marginTop: '0.25rem' }}>
          Auction ETL under the hood — staff tools stay in More tools / Advanced.
        </p>
        <p className="muted small" style={{ marginTop: '0.45rem' }}>
          Best on a computer at a desk. Phone works for a quick look, but bringing in bills and
          matching Discogs need a keyboard and a browser window for shop login.
        </p>
      </header>

      <h2>What do you want to do?</h2>
      <p className="muted small" style={{ marginTop: 0 }}>
        Three main jobs. Everything else is under More tools or Advanced in the sidebar.
      </p>
      <div className="task-grid home-primary-doors">
        {PRIMARY_DOORS.map((task) => (
          <Link key={task.to} className="task-card task-card-primary" to={task.to}>
            <strong>
              <span aria-hidden>{task.icon}</span> {task.title}
            </strong>
            <span>{task.description}</span>
          </Link>
        ))}
      </div>

      <h2>Typical path</h2>
      <div className="workflow-strip" aria-label="Typical path">
        {PRIMARY_DOORS.map((step, index) => (
          <Link key={step.to} className="workflow-step" to={step.to}>
            <span className="workflow-step-number" aria-hidden>
              {index + 1}
            </span>
            <strong>
              <span aria-hidden>{step.icon}</span> {step.title}
            </strong>
            <span className="muted small">{step.description}</span>
          </Link>
        ))}
      </div>

      <h2>More tools</h2>
      <p className="muted small" style={{ marginTop: 0 }}>
        Full listing grid, artist tracking, and staff queues — same places as before, not the
        first choice for a weekend buy check.
      </p>
      <div className="task-grid">
        {MORE_TOOLS.map((task) => (
          <Link key={`${task.to}-${task.title}`} className="task-card" to={task.to}>
            <strong>
              <span aria-hidden>{task.icon}</span> {task.title}
            </strong>
            <span>{task.description}</span>
          </Link>
        ))}
      </div>
    </div>
  )
}
