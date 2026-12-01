// Typed client for the NEXUS API. Every response shape mirrors backend/app/schemas.

export type HealthStatus = "ok" | "degraded" | "down" | "not_configured";
export type Mode = "PAPER" | "ASSISTED" | "AUTO";

export interface ComponentHealth {
  name: string;
  status: HealthStatus;
  checked_at: string;
  detail: string;
  latency_ms: number | null;
  phase: number | null;
}
export interface HealthReport {
  overall: HealthStatus;
  mode: Mode;
  components: ComponentHealth[];
}
export interface ModeOut {
  mode: Mode;
  live_locked: boolean;
  lock_reasons: string[];
}
export interface UserOut {
  username: string;
  last_login_at: string | null;
}
export interface CalendarToday {
  date_ist: string;
  status: "ok" | "unavailable";
  is_trading_day: boolean | null;
  holiday: string | null;
  session: { type: string; open_ist: string; close_ist: string } | null;
  market_open_now: boolean | null;
  next_trading_day: string | null;
  years_loaded: number[];
  detail: string;
}

export interface FeedState {
  status: string;
  subscribed: number;
  connected_at: string | null;
  last_tick_at: string | null;
  disconnected_since: string | null;
  reconnects: number;
  ticks_received: number;
  bars_written: number;
  detail: string;
  updated_at: string;
}
export interface KiteStatus {
  configured: boolean;
  connected: boolean;
  kite_user_id: string | null;
  expires_at: string | null;
  redirect_url: string;
  feed: FeedState | null;
  instruments: Record<string, number>;
  last_instrument_sync: string | null;
  universes: Record<string, number>;
  backfill: Record<string, number>;
  interval_limits: Record<string, number>;
}
export interface BrokerData<T> {
  as_of: string;
  source: "kite";
  latency: "real-time";
  data: T;
}
export interface Holding {
  tradingsymbol: string;
  exchange: string;
  quantity: number;
  t1_quantity: number;
  average_price: number;
  last_price: number;
  pnl: number;
  day_change: number;
  day_change_percentage: number;
}
export interface Margins {
  equity?: { net: number; available: { live_balance: number; cash: number }; utilised: { debits: number } };
}
export interface Coverage {
  backfill_jobs_total: number;
  daily: { instruments: number; from: string | null; to: string | null; bars: number };
  intraday: { interval: string; source: string; instruments: number; from: string; to: string; bars: number }[];
  recent_failures: { instrument_token: number; interval: string; error: string; at: string }[];
}

export interface Incident {
  id: number;
  check: string;
  severity: "info" | "warn" | "error";
  status: string;
  symbol: string | null;
  instrument_token: number | null;
  subject: string;
  details: Record<string, unknown> | null;
  first_seen_at: string;
  last_seen_at: string;
}
export interface DqRun {
  id: number;
  scope: string;
  started_at: string;
  finished_at: string | null;
  instruments: number;
  summary: { findings: Record<string, number>; new_incidents: number; resolved: number; ca_candidates: number } | null;
  notes: { calendar_unavailable_years?: number[]; impact?: string } | null;
}
export interface CorpAction {
  id: number;
  symbol: string | null;
  instrument_token: number;
  ex_date: string;
  action_type: string;
  label: string | null;
  price_factor: number;
  status: string;
  evidence: Record<string, number | null> | null;
  published_at: string;
  decided_by: string | null;
}
export interface MacroSeriesRow {
  series_id: string;
  title: string | null;
  units: string | null;
  frequency: string | null;
  category: string | null;
  pit_method: string;
  last_obs_date: string | null;
  value_now: number | null;
  value_obs_date: string | null;
  freshness: "fresh" | "stale" | "no_data";
  last_fetched_at: string | null;
  last_error: string | null;
}
export interface BreadthRow {
  date: string;
  members_used: number;
  advances: number;
  declines: number;
  unchanged: number;
  pct_above_20dma: number | null;
  pct_above_50dma: number | null;
  pct_above_200dma: number | null;
  new_52w_highs: number | null;
  new_52w_lows: number | null;
  membership_point_in_time: boolean;
}

export interface RegimeRow {
  date: string;
  trend: string;
  volatility: string;
  breadth: string;
  overlay: string;
  risk_multiplier: number;
}
export interface RegimeOut {
  latest: (RegimeRow & { inputs: Record<string, unknown>; narrative: string; rule_version: string; published_at: string }) | null;
  history: RegimeRow[];
  latency: string;
}
export interface SectorRow {
  sector: string;
  close: number;
  ret_1: number | null;
  ret_5: number | null;
  ret_20: number | null;
  ret_60: number | null;
  ret_120: number | null;
  rs_ratio: number | null;
  rs_momentum: number | null;
  quadrant: string | null;
  tail: { date: string; x: number; y: number }[];
}
export interface SectorsOut {
  date: string | null;
  method: string;
  sectors: SectorRow[];
  industries_date: string | null;
  industries: { industry: string; members: number; pct_above_50dma: number | null; avg_ret_20_pct: number | null }[];
}
export interface TechItem {
  symbol: string;
  c1: number | null;
  rs_rank: number | null;
  close: number | null;
  rsi14: number | null;
  adx14: number | null;
  atr_pct: number | null;
  rvol20: number | null;
  weekly_trend: string | null;
  structure: string | null;
  setups: string[];
  flags: string[];
}

export interface ParamSpecOut { default: number; lo: number; hi: number; description: string; integer: boolean }
export interface StrategyOut {
  id: string;
  name: string;
  version: string;
  hypothesis: string;
  params: Record<string, ParamSpecOut>;
  entry_rules: string;
  exit_rules: string;
  stop_rule: string;
  target_rule: string;
  trailing_rule: string;
  regime_suitability: Record<string, string>;
  min_sample: number;
  state: string;
}
export interface Interval { estimate: number | null; lo: number | null; hi: number | null; n: number }
export interface BacktestSummary {
  id: string;
  parent_id: string | null;
  kind: string;
  strategy_id: string;
  strategy_version: string;
  params: Record<string, number>;
  universe: string;
  status: string;
  created_at: string;
  finished_at: string | null;
  start: string;
  end: string;
  trades: number | null;
  expectancy_r: Interval | null;
  error: string | null;
}
export interface BacktestDetail extends BacktestSummary {
  config: Record<string, unknown>;
  metrics: Record<string, unknown> | null;
  bias_flags: string[] | null;
  skipped: Record<string, number> | null;
  equity: [string, number][] | null;
  data_hash: string | null;
  result_hash: string | null;
  code_commit: string;
  engine_version: string | null;
  seed: number;
  children: BacktestSummary[];
  trade_list: { symbol: string; entry_date: string; entry_price: number; exit_date: string; exit_price: number; qty: number;
    initial_stop: number; target: number | null; exit_reason: string; net_pnl: number; charges: number; r_multiple: number;
    bars_held: number }[];
}

export interface RuleRow { id: string; name: string; passed: boolean; applicable: boolean; value: unknown; limit: unknown; note: string }
export interface DecisionRecord {
  decision_id: string;
  created_at: string;
  expires_at: string;
  approved: boolean;
  approved_qty: number;
  risk_config_version: number;
  engine_version: string;
  rules: RuleRow[];
  sizing: Record<string, unknown> | null;
  multiplier: number;
  reasons: string[];
  request: Record<string, unknown>;
  signature: string;
}
export interface PortfolioAnalysis {
  equity: number;
  gross_pct: number;
  positions: { symbol: string; qty: number; value: number; weight_pct: number; sector: string | null }[];
  sectors: { sector: string; value: number; pct: number }[];
  factor_exposure: Record<string, number | null>;
  factor_limit: number;
  clusters: string[][];
  concentration_hhi: number;
  breaches: string[];
  note: string;
}

export interface PaperAccount {
  starting_capital: number; equity: number; cash: number; unsettled_cash: number; positions_value: number;
  equity_peak: number; drawdown_pct: number; day_pnl: number; week_pnl: number; month_pnl: number;
  kill_switch_engaged: boolean; last_processed_at: string | null;
  positions: { symbol: string; qty: number; avg_price: number; last_price: number | null; stop: number | null;
    target: number | null; strategy_id: string | null; bars_held: number; unrealized: number; pending_exit: string | null;
    opened_at: string }[];
}
export interface OrderRow {
  intent_id: string; tag: string; symbol: string; action: string; side: string; qty: number; filled_qty: number;
  avg_price: number | null; order_type: string; limit_price: number | null; trigger_price: number | null; state: string;
  reason: string | null; valid_for_date: string; created_at: string; broker: string; decision_id: string;
}
export interface JournalOut {
  summary: { trades: number; win_rate: (number | null)[]; expectancy_r: (number | null)[]; net_pnl: number; sample_status: string } | null;
  entries: { symbol: string; strategy_id: string | null; opened_at: string; closed_at: string; qty: number; entry_price: number;
    exit_price: number; exit_reason: string; net_pnl: number; charges: number; r_multiple: number | null; bars_held: number }[];
}

export interface FinderRow {
  symbol: string; sector: string | null; c1: number | null; rs_rank: number | null; close: number | null; rsi14: number | null;
  adx14: number | null; atr_pct: number | null; rvol20: number | null; weekly_trend: string | null; structure: string | null;
  setups: string[]; flags: string[]; median_traded_value_cr: number; watchlisted: boolean; shortlisted?: boolean; reasons?: string[];
  c5: number | null; c7: number | null; next_results: string | null;
  score: number | null; classification: string | null; coverage: number | null;
}
export interface ImportResult {
  kind: string; file_name: string; published_at: string; duplicate: boolean; file_id: string; note?: string;
  rows?: number; facts?: number; inserted?: number; restated?: number; unchanged?: number; already_held?: number;
  opened?: number; closed?: number; by_type?: Record<string, number>;
  unresolved?: string[]; unmapped?: string[]; errors?: string[]; warnings?: string[]; skipped?: string[];
}
export interface ImportRow {
  id: string; kind: string; file_name: string; published_at: string; imported_at: string; imported_by: string;
  size_bytes: number; result: ImportResult;
}
export interface EarningsRow {
  quarter_end: string; published_at: string; revenue: number | null; pat: number | null; eps: number | null;
  revenue_yoy: number | null; pat_yoy: number | null; eps_yoy: number | null; revenue_qoq: number | null;
  pat_qoq: number | null; reaction_day: string | null; reaction?: number; reaction_excess?: number;
  drift_5d?: number; drift_20d?: number; drift_20d_excess?: number;
}
export type Num = number | null;
export interface FundamentalsOut {
  symbol: string; basis: string; restated_values: number;
  snapshot: null | {
    as_of: string; formula_version: string; ratios: Record<string, Num>; forensic: Record<string, unknown>;
    inputs: Record<string, unknown>; c5: Num; c5_components: Record<string, unknown> | null; c7: Num;
    c7_components: Record<string, unknown> | null; notes: string[];
  };
  quarters: ({ period_end: string } & Record<string, number | string>)[];
  years: ({ period_end: string } & Record<string, number | string>)[];
  shareholding: { quarter_end: string; category: string; pct: number; pledged_pct: Num; published_at: string }[];
  deals: { date: string; type: string; client: string; side: string; qty: number; price: number }[];
  events: { date: string; type: string; purpose: string | null; published_at: string }[];
  next_results: null | { date: string; trading_days: number; exact: boolean; purpose: string | null };
  surveillance: string[]; surveillance_lists_loaded: string[];
  earnings: { basis: string; results: EarningsRow[]; summary: Record<string, { n: number; mean: Num; positive_share: Num }>;
              consensus: string; note: string };
}
export interface CalendarEvent {
  date: string; symbol: string; type: string; purpose: string | null; trading_days: number; exact: boolean;
  held: boolean; watchlisted: boolean;
}
export interface FlowRow { date: string; category: string; segment: string; buy_cr: number; sell_cr: number; net_cr: number; status: string }

export interface Classification {
  event_type: string; sentiment: string; novelty: string; scope: string; duration: string; confidence: number;
  injection_suspected: boolean; entities: { mention: string; type: string; source_ref: string; resolved_ref: string | null }[];
  dropped: { mention: string; reason: string }[]; credibility_note: string | null; model: string; prompt_version: string;
  created_at: string;
}
export interface ClusterRow {
  id: number; headline: string; first_published_at: string; last_published_at: string; size: number; sources: number;
  top_credibility: string; verification: string; status: string; entities: string[]; injection_flagged: boolean;
  classification: Classification | null; labelled: boolean;
}
export interface ClusterDetail {
  id: number; headline: string; verification: string; top_credibility: string; status: string;
  documents: { id: number; source_id: string; domain: string | null; url: string; title: string; summary: string | null;
               published_at: string; estimated: boolean; credibility: string; injection_flags: string[] }[];
  entities: { kind: string; ref: string; mention: string; method: string; score: number }[];
  classifications: Classification[];
  label: null | { event_type: string; direction: string; entities: string[]; note: string | null; labelled_at: string };
}
export interface LlmStatus {
  configured: boolean; model: string; daily_cap_inr: number; soft_cap_pct: number; spent_today_inr: number;
  per_agent: Record<string, { cost_inr: number; calls: number }>; by_status: Record<string, number>;
  pending_clusters: number; note: string | null;
  recent: { at: string; agent: string; model: string; status: string; input_tokens: number; output_tokens: number; cost_inr: number; error: string | null }[];
}
export interface NewsSource {
  id: string; name: string; kind: string; enabled: boolean; credibility: string | null; note: string | null; documents: number;
  last_run: null | { at: string; status: string; fetched: number; inserted: number; error: string | null };
}

export interface Impact {
  symbol: string; order: number; relationship_path: string[]; expected_direction: string;
  expected_move_range_pct: [number, number] | null; horizon_days: number; evidence: Record<string, unknown>;
  priced_in_status: string; abnormal_return_since_event_pct: number | null; confidence: string; rule_id: string | null;
  rule_status: string | null;
}
export interface MarketEventOut {
  event_id: number; kind: string; event_type: string; headline: string; first_published_at: string; detected_at: string;
  verification: string; scope: string | null; payload: Record<string, unknown>; model_versions: Record<string, string>;
  affected: Impact[]; missing_data: string[];
}
export interface RuleOut {
  rule_id: string; version: string; trigger: Record<string, unknown>; affected: { select: Record<string, unknown>; direction: string; note?: string }[];
  horizon_days: number; rationale: string; status: string; status_reason: string | null; status_at: string;
  studies: { group: string; window: string; n: number; mean: number | null; median: number | null; hit_rate: number | null; std: number | null;
             p_raw: number | null; p_adj: number | null; from: string | null; to: string | null; breakdown: Record<string, unknown> }[];
  study_id: string | null;
}
export interface GraphClaim { id: number; status: string; source: string; page: number | null; quote: string | null; confidence: number }
export interface GraphEntity {
  id: number; type: string; key: string; name: string; aliases: string[]; instrument_token: number | null;
  relationships: { id: number; direction: string; type: string; other: { id: number; type: string; key: string; name: string } | null;
                   weight: number | null; unit: string | null; verified: boolean; confidence: number; source_kind: string;
                   valid_from: string | null; valid_to: string | null; claims: GraphClaim[] }[];
  sensitivities: { factor: string; beta: number | null; se: number | null; n: number; r2: number | null; as_of: string }[];
}
export interface SensRow { symbol: string; beta: number; se: number; t: number; n: number; expected_move_pct: number; range_pct: [number, number] }
export interface DeclaredRow { symbol: string; name: string; weight: number | null; unit: string | null; verified: boolean; confidence: number; claims: GraphClaim[] }

export interface ScoreComponent { value: number | null; weight: number; name: string; reason?: string; [k: string]: unknown }
export interface ScoreOut { symbol: string; date: string; score: number | null; classification: string; coverage: number; components: Record<string, ScoreComponent>; version: string }
export interface Finding { claim: string; evidence?: string; source_refs: string[]; confidence?: number; severity?: string }
export interface AgentOut {
  id: number; run_id: number | null; agent: string; prompt_version: string | null; symbol: string | null; status: string; reason: string | null;
  output: { findings?: Finding[]; risks?: string[]; recommendation?: string; uncertainty?: string; missing_data?: string[]; sub_scores?: { name: string; value: number }[];
            objections?: Finding[]; disconfirming_evidence?: Finding[]; invalidation_conditions?: string[]; injection_suspected?: boolean;
            llm_usage?: { model: string; cost_inr: number } };
  dropped_claims: (Finding & { reason: string })[]; evidence_hash: string; created_at: string;
}
export interface RunRow { id: number; kind: string; status: string; as_of: string; started_at: string; finished_at: string | null; spent_inr: number; budget_inr: number;
  summary: Record<string, unknown>; steps: { name: string; status: string; ms: number; error?: string | null }[] }
export interface ReportSection { id: string; title: string; source: string; data: unknown }
export interface ReportOut { id: number; kind: string; title: string; as_of: string; created_at: string; run_id: number | null; sections: ReportSection[] }
export interface PlanRow { id: number; run_id: number | null; signal_id: string; symbol: string; plan: Record<string, unknown>; created_at: string }

export interface CalRow { kind: string; key: string; n: number; brier: number | null; mean_pred: number | null; hit_rate: number | null;
  details: Record<string, unknown>; as_of: string; method: string }
export interface HealthRow { strategy: string; version: string; state: string; status: string; n_live: number; mean_r_live: number | null;
  n_backtest: number; mean_r_backtest: number | null; z: number | null; p_degraded: number | null; consecutive_losses: number;
  slippage: Record<string, number | null>; reasons: string[]; as_of: string }
export interface ProposalRow { id: number; created_at: string; kind: string; target: string; proposal: Record<string, unknown>;
  evidence: Record<string, unknown>; status: string; decided_by: string | null; decided_at: string | null; note: string | null }
export interface OutcomeRow { signal_id: string; symbol: string; strategy: string; date: string; accepted: boolean; kind: string; status: string;
  hit: boolean | null; r: number | null; exit_reason: string | null; bars: number | null; mae_r: number | null; mfe_r: number | null;
  slippage_pct: number | null; p_hat: number | null }

export interface ResearchOut {
  symbol: string; name: string | null; industry: string | null; indexes: string[]; lot_size: number; tick_size: number;
  delisted_at: string | null; data_through: string | null;
  chart: import("../components/PriceChart").ChartData;
  technical: { date: string; values: Record<string, unknown>; flags: string[]; setups: string[]; c1: number | null;
    c1_components: Record<string, number> | null; rs_rank: number | null; engine_version: string } | null;
  betas: Record<string, number>;
  dq_incidents: { check: string; severity: string; subject: string; details: Record<string, unknown> | null }[];
  corporate_actions: { ex_date: string; label: string | null; status: string; factor: number }[];
  regime: { date: string; trend: string; volatility: string } | null;
  paper_position: { qty: number; avg_price: number; stop: number | null; target: number | null; strategy_id: string | null } | null;
  signals: { date: string; strategy_id: string; status: string; plan: Record<string, unknown> }[];
  journal: { closed_at: string; exit_reason: string; r_multiple: number | null; net_pnl: number }[];
  unavailable: Record<string, string>;
}
export interface SetupStat {
  strategy_id: string; name: string; version: string; trades: number; win_rate: number[] | null;
  expectancy_r: number[] | null; sample_status: string; period: string[];
}
export interface SignalRow {
  signal_id: string; date: string; symbol: string; action: string; strategy: string; plan: Record<string, unknown>;
  status: string; mode: string;
  risk: { approved: boolean; qty: number; reasons: string[]; binding: string | null; config_version: number } | null;
  order: { state: string; filled_qty: number; qty: number; avg_price: number | null; tag: string } | null;
}
export interface AuditRow {
  id: number; ts: string; actor: string; action: string; entity: string; entity_id: string | null; mode: string;
  before: unknown; after: unknown; hash: string;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// ---- Phase 15: assisted live execution
export interface LiveStatus {
  mode: Mode;
  assisted_unmet: string[];
  kite_session: boolean;
  capital_cap: number | null;
  equity: number | null;
  limits: Record<string, number>;
  acknowledgements: Record<string, { value: string; ts: string; actor: string } | null>;
  live_strategies: string[];
  reconciliation: { ts: string; ok: boolean; issues: string[]; summary: Record<string, number> } | null;
  approval_ttl_minutes: number;
  auto: {
    armed_today: boolean;
    pre_approved: string[];
    unmet: string[];
    track_record: { live_mode_days: number; live_trades: number; live_mean_r: number | null; paper_mean_r: number | null;
      z_live_vs_paper: number | null; reconciliation_issue_runs: number; compliance_review_age_days: number | null };
    limits: { max_entries_per_day: number; max_open_positions: number };
  };
}
export interface ApprovalOut {
  id: string; created_at: string; active_from: string; expires_at: string; kind: "entry" | "exit"; status: string;
  symbol: string; action: string; strategy_id: string | null; limit_price: number; stop: number | null;
  target: number | null; zone_low: number | null; zone_high: number | null; qty_preview: number | null;
  card: Record<string, unknown>; decided_at: string | null; decided_by: string | null; note: string | null;
  intent_id: string | null;
}
export interface LivePositionOut {
  symbol: string; qty: number; avg_price: number; last_price: number | null; stop: number | null;
  target: number | null; strategy_id: string | null; opened_at: string; bars_held: number;
  gtt_trigger_id: number | null; gtt_qty: number | null; pending_exit: string | null; unrealized: number;
}
export interface LiveOrderOut {
  intent_id: string; created_at: string; symbol: string; action: string; side: string; qty: number;
  order_type: string; limit_price: number | null; trigger_price: number | null; state: string; filled_qty: number;
  avg_price: number | null; reason: string | null; tag: string; broker_order_id: string | null;
}
export interface LiveTradeOut {
  symbol: string; strategy_id: string | null; opened_at: string; closed_at: string; qty: number; entry: number;
  exit: number; reason: string; net_pnl: number; charges: number; r: number | null;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    credentials: "same-origin",
    headers: { "content-type": "application/json", "x-nexus-request": "1", ...(init.headers ?? {}) },
  });
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, msg);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const api = {
  me: () => request<UserOut>("/auth/me"),
  login: (username: string, password: string, totp: string) =>
    request<UserOut>("/auth/login", { method: "POST", body: JSON.stringify({ username, password, totp }) }),
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  mode: () => request<ModeOut>("/system/mode"),
  setMode: (mode: Mode, reason: string, totp: string) =>
    request<ModeOut>("/system/mode", { method: "POST", body: JSON.stringify({ mode, reason, totp, confirm: "I UNDERSTAND" }) }),
  health: () => request<HealthReport>("/health/components"),
  calendarToday: () => request<CalendarToday>("/calendar/today"),
  kiteStatus: () => request<KiteStatus>("/kite/status"),
  kiteLoginUrl: () => request<{ url: string }>("/kite/login-url", { method: "POST" }),
  kiteLogout: () => request<void>("/kite/logout", { method: "POST" }),
  holdings: () => request<BrokerData<Holding[]>>("/broker/holdings"),
  margins: () => request<BrokerData<Margins>>("/broker/margins"),
  syncInstruments: () => request<Record<string, unknown>>("/market/instruments/sync", { method: "POST" }),
  requestBackfill: (index_name: string, interval: string, years: number) =>
    request<{ status: string }>("/market/backfill", { method: "POST", body: JSON.stringify({ index_name, interval, years }) }),
  coverage: () => request<Coverage>("/market/coverage"),
  incidents: (status = "open") =>
    request<{ open_by_severity: Record<string, number>; items: Incident[] }>(`/data/incidents?status=${status}`),
  acknowledge: (id: number) => request<void>(`/data/incidents/${id}/acknowledge`, { method: "POST" }),
  dqRuns: () => request<DqRun[]>("/data/dq/runs"),
  runDq: () => request<{ status: string }>("/data/dq/run", { method: "POST" }),
  corpActions: (status = "candidate") => request<CorpAction[]>(`/data/corporate-actions?status=${status}`),
  decideCorpAction: (id: number, confirm: boolean, announced_on?: string) =>
    request<{ status: string }>(`/data/corporate-actions/${id}/decide`, {
      method: "POST",
      body: JSON.stringify({ confirm, announced_on: announced_on || null }),
    }),
  macro: () => request<{ configured: boolean; attribution: string; latency: string; series: MacroSeriesRow[] }>("/data/macro"),
  refreshMacro: () => request<{ status: string }>("/data/macro/refresh", { method: "POST" }),
  regime: (days = 250) => request<RegimeOut>(`/market/regime?days=${days}`),
  sectors: () => request<SectorsOut>("/market/sectors"),
  technical: (sort: "c1" | "rs_rank" = "c1", limit = 30) =>
    request<{ date: string | null; score?: string; items: TechItem[] }>(`/market/technical?sort=${sort}&limit=${limit}`),
  rebuildAnalytics: (years: number) =>
    request<{ status: string }>("/market/analytics/rebuild", { method: "POST", body: JSON.stringify({ years }) }),
  strategies: () => request<StrategyOut[]>("/strategies"),
  gates: (id: string) =>
    request<{ state: string; next: string | null; unmet: string[]; evidence: Record<string, unknown>;
      history: { state: string; at: string; by: string }[] }>(`/strategies/${id}/gates`),
  setStrategyState: (id: string, state: string, totp?: string) =>
    request<{ state: string }>(`/strategies/${id}/state`, { method: "POST", body: JSON.stringify({ state, totp }) }),
  liveStatus: () => request<LiveStatus>("/live/status"),
  liveApprovals: (which: "pending" | "all" = "pending") => request<ApprovalOut[]>(`/live/approvals?which=${which}`),
  liveApprove: (id: string, totp: string) =>
    request<ApprovalOut>(`/live/approvals/${id}/approve`, { method: "POST", body: JSON.stringify({ totp }) }),
  liveReject: (id: string, note?: string) =>
    request<ApprovalOut>(`/live/approvals/${id}/reject`, { method: "POST", body: JSON.stringify({ note }) }),
  livePositions: () => request<LivePositionOut[]>("/live/positions"),
  liveOrders: () => request<LiveOrderOut[]>("/live/orders"),
  liveTrades: () => request<{ trades: LiveTradeOut[]; fills: unknown[] }>("/live/trades"),
  liveAcknowledge: (kind: "static_ip" | "compliance_review" | "auto_arm" | "auto_strategy", value: string, totp: string) =>
    request<{ kind: string; value: string; ts: string }>("/live/acknowledge", { method: "POST", body: JSON.stringify({ kind, value, totp }) }),
  autoDisarm: () => request<{ armed_today: boolean }>("/live/auto/disarm", { method: "POST" }),
  autoRevoke: (sid: string) => request<{ pre_approved: boolean }>(`/live/auto/strategies/${sid}/revoke`, { method: "POST" }),
  liveReconcile: () => request<{ ok: boolean; issues: string[] }>("/live/reconcile", { method: "POST" }),
  backtests: () => request<BacktestSummary[]>("/backtests"),
  backtest: (id: string) => request<BacktestDetail>(`/backtests/${id}`),
  runBacktest: (body: Record<string, unknown>) =>
    request<{ id: string; status: string }>("/backtests", { method: "POST", body: JSON.stringify(body) }),
  riskConfig: () =>
    request<{ version: number; config: Record<string, unknown>; defaults: Record<string, unknown> }>("/risk/config"),
  riskHistory: () => request<{ version: number; created_at: string; created_by: string; reason: string }[]>("/risk/config/history"),
  changeRiskConfig: (config: Record<string, unknown>, reason: string, totp: string) =>
    request<{ version: number }>("/risk/config", { method: "POST", body: JSON.stringify({ config, reason, totp, confirm: "I UNDERSTAND" }) }),
  riskCheck: (body: Record<string, unknown>) => request<DecisionRecord>("/risk/check", { method: "POST", body: JSON.stringify(body) }),
  riskDecisions: () =>
    request<{ decision_id: string; created_at: string; symbol: string; action: string; mode: string; approved: boolean;
      approved_qty: number; source: string; reasons: string[] }[]>("/risk/decisions"),
  portfolioAnalysis: () => request<PortfolioAnalysis & { source: string }>("/portfolio/analysis"),
  paperAccount: () => request<PaperAccount>("/paper/account"),
  paperOrders: () => request<OrderRow[]>("/paper/orders"),
  orderEvents: (id: string) => request<{ ts: string; from: string | null; to: string; detail: Record<string, unknown> | null }[]>(`/paper/orders/${id}/events`),
  paperJournal: () => request<JournalOut>("/paper/journal"),
  paperSignals: () =>
    request<{ signal_id: string; signal_date: string; symbol: string; strategy_id: string; plan: Record<string, unknown>; status: string }[]>("/paper/signals"),
  paperEquity: () => request<{ date: string; equity: number }[]>("/paper/equity"),
  killState: () => request<{ engaged: boolean; last: { ts: string; action: string; source: string; actor: string; reason: string | null } | null }>("/killswitch"),
  killEngage: (reason: string, policy: string) =>
    request<{ engaged: boolean; cancelled_entries: number }>("/killswitch/engage", { method: "POST", body: JSON.stringify({ reason, policy }) }),
  killRearm: (reason: string, totp: string) =>
    request<{ engaged: boolean }>("/killswitch/rearm", { method: "POST", body: JSON.stringify({ reason, totp }) }),
  alerts: () => request<{ id: number; created_at: string; kind: string; priority: string; text: string; status: string }[]>("/alerts"),
  notifStatus: () => request<{ telegram_configured: boolean }>("/notifications/status"),
  notifTest: () => request<{ status: string }>("/notifications/test", { method: "POST" }),
  finder: (p: Record<string, string>) =>
    request<{ date: string | null; passed: FinderRow[]; rejected: FinderRow[]; gates: string[]; score_note?: string; shortlist_size: number }>(
      `/finder?${new URLSearchParams(p).toString()}`),
  watchlist: () => request<{ symbol: string; note: string | null; added_at: string }[]>("/watchlist"),
  addWatch: (symbol: string, note?: string) => request<{ symbol: string }>("/watchlist", { method: "POST", body: JSON.stringify({ symbol, note }) }),
  removeWatch: (symbol: string) => request<void>(`/watchlist/${encodeURIComponent(symbol)}`, { method: "DELETE" }),
  research: (symbol: string, days = 500) => request<ResearchOut>(`/research/${encodeURIComponent(symbol)}?days=${days}`),
  setups: (symbol: string) => request<{ symbol: string; results: SetupStat[]; note: string }>(`/research/${encodeURIComponent(symbol)}/setups`),
  signals: () => request<SignalRow[]>("/signals"),
  audit: (p: Record<string, string>) => request<AuditRow[]>(`/audit?${new URLSearchParams(p).toString()}`),
  auditVerify: () => request<{ rows: number; intact: boolean; first_broken_id: number | null; checked_at: string }>("/audit/verify"),
  auditEntities: () => request<string[]>("/audit/entities"),
  paperAnalysis: () => request<PortfolioAnalysis & { source: string }>("/portfolio/paper-analysis"),
  importKinds: () => request<Record<string, string>>("/imports/kinds"),
  importFile: (body: { kind: string; file_name: string; content_b64: string; published_at?: string; symbol?: string;
                       status?: string; list_name?: string; source_note?: string }) =>
    request<ImportResult>("/imports", { method: "POST", body: JSON.stringify(body) }),
  imports: () => request<ImportRow[]>("/imports"),
  recomputeFundamentals: () => request<{ status: string }>("/fundamentals/recompute", { method: "POST" }),
  fundamentals: (symbol: string) => request<FundamentalsOut>(`/fundamentals/${encodeURIComponent(symbol)}`),
  eventsCalendar: (days = 30) => request<{ from: string; events: CalendarEvent[]; loaded: number; note: string }>(`/events/calendar?days=${days}`),
  flows: (days = 60) => request<{ series: FlowRow[]; net_totals_cr: Record<string, number>; note: string; latest_on_file: string | null }>(`/flows/institutional?days=${days}`),
  newsClusters: (p: Record<string, string>) =>
    request<{ clusters: ClusterRow[]; hours: number; total_recent: number }>(`/news/clusters?${new URLSearchParams(p).toString()}`),
  newsCluster: (id: number) => request<ClusterDetail>(`/news/clusters/${id}`),
  labelCluster: (id: number, body: { event_type: string; direction: string; entities: string[]; note?: string }) =>
    request<{ labelled: boolean; labelled_total: number }>(`/news/clusters/${id}/label`, { method: "POST", body: JSON.stringify(body) }),
  newsTaxonomy: () => request<{ version: string; types: Record<string, string> }>("/news/taxonomy"),
  newsSources: () => request<NewsSource[]>("/news/sources"),
  newsFetch: () => request<{ status: string }>("/news/fetch", { method: "POST" }),
  llmStatus: () => request<LlmStatus>("/llm/status"),
  evalsLatest: () => request<Record<string, unknown>>("/evals/latest"),
  graphSummary: () => request<{ entities: Record<string, number>; relationships: Record<string, number>; claims: Record<string, number> }>("/graph/summary"),
  graphSearch: (q: string) => request<{ id: number; type: string; key: string; name: string }[]>(`/graph/search?q=${encodeURIComponent(q)}`),
  graphEntity: (id: number) => request<GraphEntity>(`/graph/entities/${id}`),
  pendingClaims: () => request<{ claim_id: number; rel_type: string; from: string | null; to: string | null; weight: number | null; unit: string | null;
    source: string; page: number | null; quote: string | null; confidence: number; source_kind: string }[]>("/graph/claims/pending"),
  reviewClaim: (id: number, decision: string) => request<{ status: string }>(`/graph/claims/${id}/review`, { method: "POST", body: JSON.stringify({ decision }) }),
  importClaims: (file_name: string, content_b64: string) =>
    request<{ rows: number; imported: number; errors: string[] }>("/graph/claims/import", { method: "POST", body: JSON.stringify({ file_name, content_b64 }) }),
  extractReport: (symbol: string, file_name: string, content_b64: string) =>
    request<Record<string, unknown>>("/graph/extract", { method: "POST", body: JSON.stringify({ symbol, file_name, content_b64 }) }),
  graphSync: () => request<{ status: string }>("/graph/sync", { method: "POST" }),
  qFactor: (factor: string, move: number) => request<{ label: string; computed_for: number; significant: number; most_negative: SensRow[];
    most_positive: SensRow[]; declared: DeclaredRow[]; disagreements: { symbol: string; issue: string }[]; method: string; note: string | null }>(
    `/graph/query/factor-shock?factor=${factor}&move_pct=${move}`),
  qOwner: (q: string) => request<{ results: { asset: string; asset_type: string; owner: string; owner_name: string; verified: boolean; claims: GraphClaim[];
    us_revenue: DeclaredRow | null }[]; note: string | null }>(`/graph/query/owner?q=${encodeURIComponent(q)}`),
  qExposed: (rel: string, toType: string, to: string, industry: string) => request<{ verified: DeclaredRow[]; pending_review: DeclaredRow[]; note: string | null }>(
    `/graph/query/exposed?${new URLSearchParams({ rel, to_type: toType, to, ...(industry ? { industry } : {}) }).toString()}`),
  qShared: (symbols: string) => request<{ holdings: string[]; empirical: { factor: string; sign: string; members: { symbol: string; beta: number; se: number }[] }[];
    declared: { relationship: string; to: string; members: string[] }[]; rule: string; note: string | null }>(
    `/graph/query/shared-exposure${symbols ? `?symbols=${encodeURIComponent(symbols)}` : ""}`),
  eventRules: () => request<RuleOut[]>("/events/rules"),
  assessments: (p: Record<string, string>) => request<{ events: MarketEventOut[]; days: number }>(`/events/assessments?${new URLSearchParams(p).toString()}`),
  c4: (symbol: string) => request<{ c4: number; contributions: { headline: string; rule_id: string; contribution: number }[]; formula: string }>(`/events/c4/${encodeURIComponent(symbol)}`),
  eventsRefresh: () => request<{ status: string }>("/events/refresh", { method: "POST" }),
  scoresLatest: (limit = 50) => request<{ date: string | null; rows: ScoreOut[]; weights: Record<string, number>; note?: string }>(`/scores/latest?limit=${limit}`),
  scoreFor: (symbol: string) => request<{ symbol: string; score: ScoreOut | null; weights: Record<string, number> }>(`/scores/${encodeURIComponent(symbol)}`),
  runs: () => request<RunRow[]>("/research-runs"),
  startRun: (kind: string) => request<{ status: string }>("/research-runs", { method: "POST", body: JSON.stringify({ kind }) }),
  reports: () => request<{ id: number; kind: string; title: string; as_of: string; created_at: string; run_id: number | null }[]>("/reports"),
  report: (id: number) => request<ReportOut>(`/reports/${id}`),
  agentOutputs: (symbol: string, agent: string) => request<AgentOut[]>(`/agents/outputs?symbol=${encodeURIComponent(symbol)}&agent=${agent}&limit=1`),
  plans: (symbol?: string) => request<PlanRow[]>(`/plans${symbol ? `?symbol=${encodeURIComponent(symbol)}` : ""}`),
  learningOutcomes: (days = 180) => request<OutcomeRow[]>(`/learning/outcomes?days=${days}`),
  calibration: () => request<CalRow[]>("/learning/calibration"),
  learningHealth: () => request<{ strategies: HealthRow[]; input_drift: { date?: string; components?: Record<string, { psi: number | null; flag: string | null }>; note?: string } }>("/learning/health"),
  proposals: () => request<Record<string, ProposalRow[]>>("/learning/proposals"),
  decideProposal: (id: number, decision: string, totp: string, note?: string) =>
    request<{ status: string }>(`/learning/proposals/${id}/decision`, { method: "POST", body: JSON.stringify({ decision, totp, note }) }),
  learningRun: () => request<{ status: string }>("/learning/run", { method: "POST" }),
  breadth: (days = 90) => request<{ universe: string; latency: string; rows: BreadthRow[] }>(`/data/breadth?days=${days}`),
};

export const inr = (n: number) =>
  (n < 0 ? "-₹" : "₹") + Math.abs(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function fmtTimeIst(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false });
}

export function fmtIst(iso: string): string {
  return new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour12: false }) + " IST";
}
