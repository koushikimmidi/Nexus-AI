// The 19 dashboard screens from spec §31, with the roadmap phase (docs/ROADMAP.md) that delivers each.
export interface Screen {
  path: string;
  label: string;
  phase: number;
  built: boolean;
}

export const SCREENS: Screen[] = [
  { path: "/", label: "Command Centre", phase: 1, built: true },
  { path: "/events", label: "Global Event Monitor", phase: 11, built: true },
  { path: "/macro", label: "Macro & Cross-Asset", phase: 3, built: true },
  { path: "/market", label: "Market Intelligence", phase: 4, built: true },
  { path: "/sectors", label: "Sector & Theme Hub", phase: 4, built: true },
  { path: "/finder", label: "Stock Finder", phase: 8, built: true },
  { path: "/research", label: "Stock Research", phase: 8, built: true },
  { path: "/graph", label: "Knowledge Graph", phase: 11, built: true },
  { path: "/signals", label: "Signals", phase: 8, built: true },
  { path: "/approvals", label: "Approval Queue", phase: 15, built: true },
  { path: "/portfolio", label: "Portfolio", phase: 8, built: true },
  { path: "/strategies", label: "Strategy Laboratory", phase: 5, built: true },
  { path: "/learning", label: "Learning Loop", phase: 13, built: true },
  { path: "/paper", label: "Paper Trading", phase: 7, built: true },
  { path: "/orders", label: "Orders", phase: 7, built: true },
  { path: "/reports", label: "Research Reports", phase: 12, built: true },
  { path: "/risk", label: "Risk Centre", phase: 6, built: true },
  { path: "/health", label: "Data Health", phase: 1, built: true },
  { path: "/audit", label: "Audit Log", phase: 8, built: true },
  { path: "/settings", label: "Settings", phase: 1, built: true },
];
