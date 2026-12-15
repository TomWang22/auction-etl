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
  /** Match Streamlit: Start here open; others start collapsed */
  defaultOpen?: boolean
  items: NavItem[]
}

/** Mirror app/navigation.py — same sections, labels, icons, and grouping. */
export const NAV_SECTIONS: NavSection[] = [
  {
    title: 'Start here',
    description: 'Review a sale, bring in the latest ones, or match a new listing.',
    defaultOpen: true,
    items: [
      {
        path: '/home',
        label: 'Home',
        icon: '🏠',
        helpText: 'Start here and choose the job you want to do.',
      },
      {
        path: '/collection',
        label: 'My collection',
        icon: '💿',
        helpText:
          'Shelf, Acquisition, and Spend — bring in eBay, Buyee, and Record City copies, then see landed cost charts.',
      },
      {
        path: '/',
        label: 'Review marketplace sales',
        icon: '🔎',
        helpText:
          'Search Yahoo Auctions, Yahoo フリマ, eBay, and Gripsweat sales and inspect listing and pressing details.',
      },
      {
        path: '/refresh',
        label: 'Refresh marketplace sales',
        icon: '🔄',
        helpText:
          'Check configured marketplaces for the latest available sales and process the refreshed data.',
      },
      {
        path: '/artists',
        label: 'Artists to track',
        icon: '🎵',
        helpText:
          'See which artists marketplace refreshes currently search for and open those searches.',
      },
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
    ],
  },
  {
    title: 'Analysis & reports',
    description: 'Sale history, pricing, data quality, and previous refresh results.',
    defaultOpen: true,
    items: [
      {
        path: '/sales-by-pressing',
        label: 'Sales by pressing',
        icon: '📈',
        helpText:
          'Analyze completed sales for exact catalog numbers and physical pressings.',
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
    ],
  },
  {
    title: 'Pressing library',
    description: 'Physical pressing identities, expected contents, and supporting evidence.',
    defaultOpen: false,
    items: [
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
    ],
  },
  {
    title: 'Advanced tools',
    description:
      'Less frequently used configuration, cleanup, and audited reference-maintenance tools.',
    defaultOpen: false,
    items: [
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
