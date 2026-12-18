export interface NavItem {
  path: string
  label: string
  /** Role cue — same emoji icons as Streamlit app/navigation.py */
  icon: string
  helpText?: string
  /** Remaining generic summary stubs until fully ported */
  slug?: string
}

export interface NavSection {
  title: string
  description: string
  /** Start-here doors stay open; Advanced starts collapsed */
  defaultOpen?: boolean
  items: NavItem[]
}

/**
 * Collector front doors first — My records / Market prices / Keep data fresh.
 * Staff tools (match, pressings, evidence, rules) live under Advanced so a
 * weekend buyer is not asked to pick among warehouse jobs.
 */
export const NAV_SECTIONS: NavSection[] = [
  {
    title: 'Start here',
    description: 'Your copies, what they sold for, and fresher marketplace data.',
    defaultOpen: true,
    items: [
      {
        path: '/home',
        label: 'Home',
        icon: '🏠',
        helpText: 'Pick a job — records you own, market prices, or refresh sales.',
      },
      {
        path: '/collection',
        label: 'My records',
        icon: '💿',
        helpText:
          'Purchased (= owned) copies — bring in shop bills, match Discogs, fill condition, see spend.',
      },
      {
        path: '/sales-by-pressing',
        label: 'Market prices',
        icon: '📈',
        helpText:
          'What your copies (and others) sold for — including what you paid when you own a sale.',
      },
      {
        path: '/refresh',
        label: 'Keep data fresh',
        icon: '🔄',
        helpText:
          'Freshen marketplace sales (not your bills — those come in under My records).',
      },
    ],
  },
  {
    title: 'Market desk',
    description: 'Browse and fix individual marketplace listings when you need the full grid.',
    defaultOpen: false,
    items: [
      {
        path: '/',
        label: 'Review marketplace sales',
        icon: '🔎',
        helpText:
          'Search Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat sales and inspect listing details.',
      },
      {
        path: '/artists',
        label: 'Artists to track',
        icon: '🎵',
        helpText: 'Choose which artists marketplace refreshes search for.',
      },
    ],
  },
  {
    title: 'Advanced',
    description:
      'Matching queues, pressing library, evidence, data quality, and maintenance — for staff workflows.',
    defaultOpen: false,
    items: [
      {
        path: '/match',
        label: 'Match new listings',
        icon: '📥',
        helpText:
          'Review newly collected listings and connect each one to the correct physical pressing.',
      },
      {
        path: '/completeness',
        label: 'Check listing completeness',
        icon: '✅',
        helpText:
          'Compare one auction copy with the expected contents of its assigned pressing.',
      },
      {
        path: '/data-quality',
        label: 'Data quality & readiness',
        icon: '📊',
        helpText:
          'See which listings contain enough reviewed data for reliable comparisons.',
      },
      {
        path: '/completeness-history',
        label: 'Completeness history',
        icon: '🕘',
        helpText:
          'Review historical completeness snapshots and how pressing assessments changed over time.',
      },
      {
        path: '/refresh-history',
        label: 'Refresh history & exports',
        icon: '📄',
        helpText: 'Inspect previous refresh results and create reports or exports.',
      },
      {
        path: '/pressings',
        label: 'Manage pressings',
        icon: '💿',
        helpText:
          'Create or update pressing identities, catalog numbers, labels, matrices, countries, and years.',
      },
      {
        path: '/pressing-contents',
        label: 'Edit pressing contents',
        icon: '📦',
        helpText:
          'Define the components and quantities expected for an exact physical pressing.',
      },
      {
        path: '/evidence',
        label: 'Add pressing evidence',
        icon: '📚',
        helpText: 'Add reviewed evidence supporting pressing identity or completeness claims.',
      },
      {
        path: '/evidence-bulk',
        label: 'Review evidence in bulk',
        icon: '🧾',
        helpText: 'Manage evidence sources and review multiple listing observations together.',
      },
      {
        path: '/guided-workflow',
        label: 'Guided pressing workflow',
        icon: '🧭',
        helpText:
          'Work through pressing identity, evidence, completeness, condition, comparables, and readiness.',
      },
      {
        path: '/normalize',
        label: 'Normalize & clean data',
        icon: '🧹',
        helpText:
          'Resolve structured cleanup, normalization, and comparable-data decisions.',
      },
      {
        path: '/scoring-rules',
        label: 'Scoring rules',
        icon: '⚖️',
        helpText: 'Review the explicit rules used to calculate listing and market verdicts.',
      },
      {
        path: '/media-rules',
        label: 'Media rules & defaults',
        icon: '🧩',
        helpText:
          'Configure expected component behavior for LPs, CDs, cassettes, DVDs, and other media.',
      },
      {
        path: '/record-maintenance',
        label: 'Advanced record maintenance',
        icon: '🗃️',
        helpText:
          'Maintain low-level reference records, revision history, restores, and audited bulk imports.',
      },
    ],
  },
]

export const GENERIC_ITEMS: NavItem[] = NAV_SECTIONS.flatMap((s) => s.items).filter(
  (i) => i.slug,
)
