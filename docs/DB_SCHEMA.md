# Database Schema (v0.1, proposed)

Postgres 16 + TimescaleDB + pgvector. All timestamps `timestamptz` in UTC. All changes via Alembic migrations.

**Conventions**
- Fact tables carry `source text`, `published_at timestamptz` (when the fact became public), `ingested_at timestamptz default now()`.
- Versioned tables carry `version int`, `valid_from`, `valid_to` (null = current) — restatements add a row, never update.
- `(H)` = Timescale hypertable. `(A)` = append-only (UPDATE/DELETE revoked by a trigger).
- IDs: `bigint identity` for high-volume rows, `uuid` for decisions/intents/runs.

## 1. ERD (core domains)

```mermaid
erDiagram
  instruments ||--o{ candles_1d : has
  instruments ||--o{ candles_intraday : has
  instruments ||--o{ corporate_actions : has
  instruments ||--o{ index_constituents : member_of
  instruments ||--o{ financial_statements : reports
  instruments ||--o{ surveillance_lists : flagged
  documents ||--o{ document_chunks : split_into
  documents ||--o{ news_items : source_of
  news_items }o--|| event_clusters : grouped_in
  event_clusters ||--o{ events : yields
  events ||--o{ event_impacts : affects
  event_impacts }o--|| instruments : on
  transmission_rules ||--o{ event_impacts : explains
  kg_entities ||--o{ kg_relationships : from_to
  kg_relationships ||--o{ kg_claims : evidenced_by
  kg_claims }o--|| documents : cites
  instruments ||--o{ factor_sensitivities : has
  scan_runs ||--o{ candidate_scores : produces
  candidate_scores ||--o| signals : may_become
  strategies ||--o{ strategy_versions : versions
  strategy_versions ||--o{ signals : generates
  strategy_versions ||--o{ backtests : tested_by
  backtests ||--o{ backtest_trades : contains
  signals ||--o| redteam_reviews : challenged_by
  signals ||--|| risk_decisions : judged_by
  risk_configs ||--o{ risk_decisions : under
  risk_decisions ||--o| order_intents : authorises
  order_intents ||--o| approvals : needs
  order_intents ||--o{ orders : becomes
  orders ||--o{ order_events : history
  orders ||--o{ trades : fills
  trades }o--|| positions : updates
  signals ||--o| signal_outcomes : evaluated_as
  agent_runs ||--o{ agent_outputs : produce
  agent_runs ||--o{ llm_calls : spend
```

## 2. Table definitions

### Reference & market data
| Table | Key columns | Notes |
|---|---|---|
| `instruments` | `instrument_token PK`, `exchange`, `tradingsymbol`, `isin`, `name`, `segment`, `instrument_type`, `lot_size`, `tick_size`, `expiry`, `strike`, `listed_from`, `listed_to`, `last_seen_at` | Synced daily from Kite; never deleted (delisted keep `listed_to`) |
| `instrument_history` | `id`, `instrument_token`, `field`, `old`, `new`, `effective_at`, `source` | Symbol changes, listing/delisting |
| `index_constituents` | `index_name`, `instrument_token`, `valid_from`, `valid_to`, `weight`, `source` | Point-in-time membership |
| `trading_calendar` | `date PK`, `exchange`, `is_trading_day`, `session_type` (normal/muhurat/special), `open_ist`, `close_ist`, `source_url` | Holiday-aware scheduler |
| `candles_1d` (H) | `instrument_token`, `ts`, `o,h,l,c`, `volume`, `oi`, `adj_factor`, `source`, `ingested_at` | Raw; adjusted view computed via `adj_factor` |
| `candles_intraday` (H) | + `interval` (1m/5m/15m/60m) | Compressed after 30 days |
| `ticks` (H) | `instrument_token`, `ts`, `ltp`, `volume`, `oi`, `depth jsonb` | Retention 7 days |
| `corporate_actions` | `id`, `instrument_token`, `type`, `ex_date`, `ratio_num`, `ratio_den`, `amount`, `source`, `published_at`, `confirmed bool` | Unconfirmed actions block adjusted backtests |
| `market_breadth` (H) | `ts`, `universe`, `advances`, `declines`, `pct_above_20/50/200`, `new_highs`, `new_lows` | Computed |
| `delivery_stats` | `instrument_token`, `date`, `deliverable_qty`, `delivery_pct`, `source`, `published_at` | |
| `derivatives_oi` (H) | `instrument_token`, `ts`, `oi`, `oi_change`, `basis`, `buildup_class` | |
| `option_chain_snapshots` (H) | `underlying`, `expiry`, `ts`, `strike`, `type`, `ltp`, `oi`, `iv`, `volume` | Stored forward |
| `surveillance_lists` | `instrument_token`, `list` (ASM/GSM/ESM/T2T/FO_BAN/SUSPENDED), `stage`, `valid_from`, `valid_to`, `source`, `published_at` | Hard gate input |

### Fundamentals, ownership, flows
| Table | Key columns |
|---|---|
| `financial_statements` | `id`, `instrument_token`, `period_end`, `period_type`, `consolidated bool`, `line_item`, `value`, `currency`, `version`, `published_at`, `source_doc_id` |
| `ratios` | `instrument_token`, `as_of`, `ratio`, `value`, `formula_version` |
| `forensic_scores` | `instrument_token`, `as_of`, `piotroski`, `altman_z`, `beneish_m`, `accruals`, `formula_version` |
| `estimates` | `instrument_token`, `period`, `metric`, `value`, `provider`, `published_at` (empty on free path) |
| `shareholding` | `instrument_token`, `quarter`, `category`, `pct`, `pledged_pct`, `published_at` |
| `institutional_flows` | `date`, `category` (FII/DII), `segment`, `buy`, `sell`, `net`, `status` (PROVISIONAL/FINAL), `published_at` |
| `bulk_block_deals` | `date`, `instrument_token`, `deal_type`, `client`, `side`, `qty`, `price`, `published_at` |
| `mf_holdings` | `month`, `scheme`, `instrument_token`, `qty`, `pct_aum`, `published_at` |

### Macro & global
`macro_series` (`series_id`, `name`, `unit`, `frequency`, `source`) · `macro_observations` (H) (`series_id`, `period`, `value`, `vintage`, `published_at`) · `macro_releases` (`series_id`, `release_at`, `actual`, `expected`, `previous`, `surprise`) · `commodity_prices` (H) · `fx_rates` (H) · `global_indices` (H) — all with `source`, `published_at`.

### Documents, news, events, knowledge graph
| Table | Key columns |
|---|---|
| `documents` | `doc_id uuid`, `url`, `source`, `doc_type`, `content_hash UNIQUE`, `storage_path`, `published_at`, `licence_class` (FULLTEXT/SUMMARY_ONLY) |
| `document_chunks` | `chunk_id`, `doc_id`, `page`, `text`, `embedding vector(…)` |
| `news_items` | `id`, `doc_id`, `headline`, `summary`, `url`, `source`, `credibility_tier`, `published_at`, `cluster_id` |
| `event_clusters` | `cluster_id`, `first_published_at`, `first_credible_source`, `item_count` |
| `events` | `event_id`, `cluster_id`, `event_type`, `scope`, `sentiment`, `novelty`, `expected_duration`, `verification_status`, `classifier_version`, `detected_at` |
| `event_impacts` | `event_id`, `instrument_token`, `order`, `relationship_path jsonb`, `expected_direction`, `move_lo`, `move_hi`, `horizon_days`, `evidence jsonb`, `priced_in_status`, `abnormal_return`, `confidence`, `rule_id` |
| `transmission_rules` | `rule_id`, `version`, `trigger`, `affected_selector jsonb`, `direction`, `rationale`, `status` (UNVALIDATED/VALIDATED/DECAYING/RETIRED) |
| `transmission_rule_performance` | `rule_id`, `version`, `as_of`, `n`, `hit_rate`, `mean_ar`, `p_adj` |
| `event_study_results` | `study_id`, `version`, `event_type`, `group`, `window`, `n`, `mean`, `median`, `hit_rate`, `std`, `p_raw`, `p_adj`, `date_from`, `date_to`, `regime_breakdown jsonb` |
| `kg_entities` | `entity_id`, `type`, `name`, `aliases text[]`, `instrument_token null` |
| `kg_relationships` | `rel_id`, `from_entity`, `to_entity`, `type`, `weight`, `valid_from`, `valid_to`, `confidence`, `verified bool` |
| `kg_claims` | `claim_id`, `rel_id`, `source_doc_id`, `page`, `quote`, `extracted_at`, `confidence`, `verified bool`, `extractor_version` |
| `factor_sensitivities` | `instrument_token`, `factor`, `window_days`, `as_of`, `beta`, `se`, `t`, `r2`, `n` |

### Analysis, scoring, strategies
`regimes` (`ts`, `trend`, `volatility`, `breadth`, `risk_overlay`, `inputs jsonb`, `rule_version`) · `sector_metrics` (H) · `themes` · `indicator_values` (H) (`instrument_token`, `interval`, `ts`, `indicator`, `params_hash`, `value`, `indicator_version`) · `scan_runs` (`run_id`, `started_at`, `universe`, `regime_id`, `config_version`) · `candidate_scores` (`run_id`, `instrument_token`, `gates jsonb`, `stage1 jsonb`, `components jsonb`, `total`, `weights_version`, `classification`) · `strategies` · `strategy_versions` (`strategy_id`, `version`, `params jsonb`, `code_hash`, `created_at`) · `strategy_states` (`strategy_id`, `state`, `changed_at`, `changed_by`, `evidence_ref`) · `backtests` (`backtest_id`, `strategy_version`, `params`, `data_snapshot_id`, `git_commit`, `seed`, `metrics jsonb`, `bias_flags text[]`) · `backtest_trades`.

### Agents & LLM
`agent_runs` (`run_id`, `agent`, `agent_version`, `prompt_version`, `started_at`, `status`) · `agent_outputs` (`run_id`, `symbol`, `output jsonb`, `validated bool`, `dropped_claims int`) · `llm_calls` (`call_id`, `run_id`, `model`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `batch bool`, `cost_usd`, `cost_inr`, `content_hash`).

### Decisions, risk, execution
| Table | Key columns |
|---|---|
| `signals` | `signal_id uuid`, `instrument_token`, `action_type`, `strategy_version`, `regime_id`, `score_id`, `entry`, `entry_zone_lo/hi`, `stop`, `stop_basis`, `t1,t2,t3`, `target_basis`, `trailing_rule`, `time_stop`, `plan jsonb`, `evidence jsonb`, `mode`, `created_at` |
| `rejections` | `id`, `instrument_token`, `stage` (gate/score/strategy/risk), `reasons jsonb`, `run_id`, `created_at` |
| `redteam_reviews` | `signal_id`, `objections jsonb`, `invalidations jsonb`, `missing_data`, `agent_run_id` |
| `risk_configs` (A) | `version`, `config jsonb`, `created_at`, `created_by`, `reason` |
| `risk_decisions` (A) | `decision_id uuid`, `signal_id`, `risk_config_version`, `approved bool`, `approved_qty`, `rules jsonb` (every rule: value, limit, pass), `signature`, `expires_at` |
| `order_intents` | `intent_id uuid`, `decision_id`, `tag` (≤20 chars), `state`, `broker` (PAPER/ZERODHA), `qty`, `order_type`, `price`, `trigger` |
| `approvals` (Phase 15 as built) | `id`, `kind` (entry/exit), `status`, `active_from`, `expires_at`, `limit_price`, `stop`, `target`, entry zone, `card jsonb`, `decided_by/at`, `decision_id`, `intent_id` |
| `live_positions` / `live_fills` (A) / `live_trades` (A) / `live_equity_snapshots` / `live_acknowledgements` (A) | Phase 15 as built: NEXUS-opened live positions with their GTT, broker trades, closed live round-trips, daily live-slice equity, your static-IP/compliance records |
| `orders` | `order_id`, `intent_id`, `broker_order_id`, `status`, `filled_qty`, `avg_price`, `status_message` |
| `order_events` (A) | `order_id`, `ts`, `status`, `payload jsonb` |
| `trades` | `trade_id`, `order_id`, `qty`, `price`, `ts`, `charges jsonb` |
| `positions` | `account`, `instrument_token`, `product`, `qty`, `avg_price`, `stop`, `targets`, `opened_at`, `strategy_version`, `signal_id` |
| `holdings_snapshots` | `account`, `ts`, `payload jsonb` |
| `reconciliation_runs` (A) | Phase 15 as built: `id`, `ts`, `ok`, `issues jsonb`, `summary jsonb` (live orders/positions/GTTs live in `order_intents.broker_order_id` + the live_* tables) |
| `paper_accounts` | `account_id`, `starting_capital`, `cash`, `created_at` |
| `system_mode` (A history) | `mode`, `changed_at`, `changed_by`, `reason` |
| `kill_switch_events` (A) | `ts`, `action` (ENGAGE/REARM), `source`, `policy` |

### Learning, alerts, audit, health
`journal_entries` · `signal_outcomes` (`signal_id`, `mfe`, `mae`, `exit_reason`, `r_multiple`, `net_pnl`, `holding_days`) · `calibration_metrics` (`as_of`, `subject`, `brier`, `bins jsonb`) · `alerts` (`alert_id`, `type`, `dedup_key`, `payload`, `sent_at`, `channel`, `mode`) · `audit_log` (A) (`id`, `ts`, `actor`, `action`, `entity`, `entity_id`, `before jsonb`, `after jsonb`, `mode`, `prev_hash`, `hash` — hash-chained) · `system_health` (H) · `data_quality_incidents` (`id`, `source`, `type`, `severity`, `opened_at`, `resolved_at`, `details`).
