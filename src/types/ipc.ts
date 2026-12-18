// STALZONE MASTER v2.0.0 — Shared TypeScript IPC Contract

export type RouteId =
  | 'snowman'
  | 'stats'
  | 'patterns'
  | 'simulator'
  | 'items'
  | 'builds'
  | 'ttk'
  | 'modules'
  | 'barter'
  | 'upgrades'
  | 'sensitivity'
  | 'pda_format'
  | 'economy'
  | 'tier_list'
  | 'map'
  | 'online_hub'
  | 'settings'
  | 'diagnostics';

export type CellState = 'unknown' | 'blue' | 'green' | 'yellow';
export type GameMode = 'auto' | 'snowman' | 'turbovik';
export type ThemeMode = 'winter' | 'dark';
export type SnowfallIntensity = 'light' | 'medium' | 'blizzard';
export type MapPreset = 'pda_center' | 'mini_tr' | 'mini_tl' | 'custom';

export interface AppInfo {
  name: string;
  version: string;
  repo: string;
  is_tauri: boolean;
  data_dir: string;
  db_items_count: number;
}

export interface AppConfig {
  hotkeys: Record<string, string>;
  capture_fps: number;
  auto_hide: boolean;
  auto_detect_enabled: boolean;
  minimal_mode: boolean;
  overlay_opacity: number;
  game_mode: GameMode;
  show_runner_up: boolean;
  show_zero_markers: boolean;
  sound_alerts: boolean;
  use_adaptive_prior: boolean;
  adaptive_prior_alpha: number;
  theme: ThemeMode;
  safe_manual_mode: boolean;
  check_updates_on_startup: boolean;
  skipped_version: string;
  onboarding_completed: boolean;
  snowfall_enabled: boolean;
  snowfall_intensity: SnowfallIntensity;
  sleep_when_game_closed: boolean;
  map_url: string;
  map_preset: MapPreset;
  map_opacity: number;
  map_click_through: boolean;
  map_exclude_capture: boolean;
  map_compact_css: boolean;
  map_auto_unload_minutes: number;
  ultra_light_tray: boolean;
  sidebar_collapsed: boolean;
  exbo_api_token: string;
  last_db_sync: string;
}

export interface DiagnosticCheck {
  id: string;
  label: string;
  status: 'ok' | 'warn' | 'error';
  detail: string;
}

export interface DiagnosticsResult {
  checks: DiagnosticCheck[];
  game_window_found: boolean;
  game_window_title: string;
  dpi_scale: number;
  wda_supported: boolean;
  hotkey_conflicts: string[];
  app_ram_mb: number;
}

export interface MemoryStats {
  process_rss_mb: number;
  map_engine_loaded: boolean;
  db_loaded_ms: number;
  capture_sleeping: boolean;
}

export interface UpdateInfo {
  current_version: string;
  latest_version: string;
  release_url: string;
  download_url: string;
  sha256_url: string;
  release_notes: string;
  published_at: string;
  size_bytes: number;
}

export interface UpdateProgress {
  downloaded_bytes: number;
  total_bytes: number;
  percent: number;
  stage: 'downloading' | 'verifying' | 'ready' | 'error';
  message?: string;
}

// --- Snowman Solver, Vision & Analytics ---

export interface MoveRecommendation {
  cell: number;
  row: number;
  col: number;
  expected_clicks: number;
  p_yellow: number;
  p_green: number;
  p_blue: number;
  info_gain: number;
  reason?: string;
}

export interface SolveResult {
  cells: CellState[];
  hypotheses_count: number;
  expected_remaining_clicks: number;
  recommendations: MoveRecommendation[];
  cell_probs: number[]; // length 30, P(yellow) per cell
  method: string; // "opening_book" | "exact_dp" | "expectimax" | "forced"
  solve_time_ms: number;
  is_complete: boolean;
  is_consistent: boolean;
  yellows_found: number;
  clicks_made: number;
}

export interface SnowmanLiveState {
  board: CellState[];
  solve: SolveResult;
  paused: boolean;
  safe_manual_mode: boolean;
  game_mode: GameMode;
  detected_mode: 'snowman' | 'turbovik';
  cv_status: 'active' | 'sleeping' | 'uncalibrated' | 'manual' | 'conflict';
  cv_fps: number;
  game_window_found: boolean;
  calibrated: boolean;
  conflict_message?: string;
}

export interface CardRecord {
  timestamp: string;
  mode: 'snowman' | 'turbovik';
  cost_per_click: number;
  clicks_used: number;
  coals_spent: number;
  duration_sec: number;
  source: 'live' | 'manual';
  yellow_cells?: number[];
  move_history?: Array<{
    step: number;
    cell: number;
    result: CellState;
    recommended_cell: number;
    ev_before: number;
  }>;
}

export interface StatsResponse {
  summary: {
    total_cards: number;
    snowman_cards: number;
    turbovik_cards: number;
    total_clicks: number;
    total_coals_spent: number;
    avg_clicks_per_card: number;
    best_card_clicks: number;
    worst_card_clicks: number;
    coals_saved_vs_random: number;
    coals_saved_vs_diamond: number;
  };
  detailed: {
    clicks_histogram: Record<string, number>;
    recent_clicks: number[];
    rolling_avg: number[];
    luck_index: number;
    deviation_extra_clicks: number;
    follow_rate: number;
    current_streak_le11: number;
    best_streak_le11: number;
    avg_duration_sec: number;
    cards_per_hour: number;
  };
  history: CardRecord[];
}

export interface PatternAnalysis {
  sample_size: number;
  cell_frequencies: number[]; // length 30
  cell_z_scores: number[]; // length 30
  chi2_stat: number;
  chi2_p_value: number;
  clustering_score: number;
  zone_rates: {
    corners: number;
    edges: number;
    center: number;
  };
  consecutive_repeat_rate: number;
  kfold_uniform_ev: number;
  kfold_adaptive_ev: number;
  verdict: string;
}

export interface BenchmarkResult {
  games: number;
  solver_mean: number;
  solver_median: number;
  solver_p95: number;
  solver_avg_ms_per_move: number;
  diamond_mean: number;
  random_mean: number;
  solver_histogram: Record<string, number>;
  diamond_histogram: Record<string, number>;
  random_histogram: Record<string, number>;
  elapsed_ms: number;
}

// --- EXBO Database & Native Calculators ---

export interface DbMeta {
  items_count: number;
  barter_settlements: number;
  hideout_recipes: number;
  commit_sha: string;
  synced_at: string;
  load_time_ms: number;
  snapshot_size_kb: number;
}

export interface ItemStat {
  key: string;
  label: string;
  value: string;
  numeric?: number;
  min?: number;
  max?: number;
  unit?: string;
  group?: string;
}

export interface ItemSummary {
  id: string;
  name: string;
  category: string;
  category_label: string;
  rank: 'NEWBIE' | 'STALKER' | 'VETERAN' | 'MASTER' | 'LEGEND' | string;
  icon_url: string;
  weight?: number;
  primary_metric?: string;
}

export interface ItemDetail extends ItemSummary {
  description: string;
  stats: ItemStat[];
  raw_stats: Record<string, number>;
}

export interface ArtifactSlotInput {
  item_id: string;
  quality_pct: number; // 0..150
  upgrade: number; // 0..15
}

export interface BuildInput {
  name?: string;
  armor_id?: string | null;
  armor_upgrade: number;
  container_id?: string | null;
  artifacts: ArtifactSlotInput[];
}

export interface ContaminationMetric {
  key: 'radiation' | 'bio' | 'psy' | 'thermal' | 'frost';
  label: string;
  value: number;
  protection: number;
  threshold: number;
  overloaded: boolean;
}

export interface BuildCalcResult {
  ehp: number;
  hp: number;
  bullet_resistance: number;
  vitality: number;
  speed_pct: number;
  stamina_regen: number;
  healing_effectiveness: number;
  carry_weight: number;
  reaction_burn: number;
  reaction_laceration: number;
  container_slots: number;
  container_effectiveness: number;
  container_inner_protection: number;
  contaminations: ContaminationMetric[];
  warnings: string[];
  stat_breakdown: Record<string, number>;
}

export interface SavedBuild {
  id: string;
  name: string;
  updated_at: string;
  input: BuildInput;
  summary_ehp?: number;
  summary_br?: number;
  summary_speed?: number;
}

export interface TtkInput {
  weapon_id: string;
  weapon_upgrade: number;
  bullet_id?: string | null;
  target_bullet_res: number;
  target_vitality: number;
  target_hp: number;
  hit_zone: 'head' | 'body' | 'limbs';
  max_distance: number;
}

export interface TtkPoint {
  distance: number;
  damage_per_shot: number;
  btk: number;
  ttk_ms: number;
  dps: number;
  needs_reload: boolean;
}

export interface TtkResult {
  weapon_name: string;
  bullet_name: string;
  rate_of_fire: number;
  clip_size: number;
  reload_time: number;
  head_mult: number;
  points: TtkPoint[];
  point_10m: TtkPoint;
  point_35m: TtkPoint;
  point_75m: TtkPoint;
}

export interface AttachmentItem {
  id: string;
  name: string;
  slot: string;
  rank: string;
  icon_url: string;
  modifiers: Record<string, number>;
}

export interface ModuleCalcResult {
  weapon_name: string;
  base: Record<string, number>;
  modified: Record<string, number>;
  deltas_pct: Record<string, number>;
}

export interface BarterTarget {
  item_id: string;
  name: string;
  rank: string;
  category: string;
  settlement: string;
  settlement_level: number;
  icon_url: string;
}

export interface BarterTreeNode {
  item_id: string;
  name: string;
  rank: string;
  icon_url: string;
  settlement?: string;
  settlement_level?: number;
  quantity: number;
  owned: boolean;
  money: number;
  trade_coins: number;
  children: BarterTreeNode[];
}

export interface ShoppingItem {
  item_id: string;
  name: string;
  icon_url: string;
  quantity: number;
  category: string;
}

export interface BarterTreeResult {
  root: BarterTreeNode;
  total_money: number;
  total_trade_coins: number;
  shopping_list: ShoppingItem[];
  settlements_required: Array<{ name: string; level: number }>;
}

export interface HideoutRecipe {
  id: string;
  name: string;
  station: string;
  level: number;
  result_item: string;
  result_qty: number;
  energy_cost: number;
  craft_time_sec: number;
  ingredients: Array<{ name: string; quantity: number }>;
}

export interface UpgradeCalcResult {
  from_level: number;
  to_level: number;
  kind: 'gear' | 'artifact';
  expected_attempts: number;
  p90_attempts: number;
  guaranteed_max_attempts: number;
  expected_tools: number;
  expected_parts: number;
  expected_cost: number;
  p90_cost: number;
  steps: Array<{
    level: number;
    base_chance_pct: number;
    pity_cap: number;
    expected_tries: number;
    expected_cost: number;
  }>;
}

export interface SensitivityResult {
  stalzone_sens: number;
  cm_per_360: number;
  in_per_360: number;
  conversions: Record<string, number>;
}

export interface PdaFormatResult {
  raw_tagged: string;
  plain_text: string;
  char_count: number;
}

export interface EconomyResult {
  kind: 'battlepass' | 'arsenal' | 'donate';
  headline_value: string;
  headline_label: string;
  rows: Array<{ label: string; value: string; accent?: 'ok' | 'gold' | 'danger' }>;
}

export interface TierList {
  id: string;
  name: string;
  updated_at: string;
  tiers: Record<'S' | 'A' | 'B' | 'C' | 'D', ItemSummary[]>;
}

export interface MapState {
  visible: boolean;
  loaded: boolean;
  click_through: boolean;
  preset: MapPreset;
  opacity: number;
  url: string;
  compact_css: boolean;
  exclude_capture: boolean;
  auto_unload_minutes: number;
  idle_seconds: number;
}

export interface ExboApiAuctionResult {
  status: 'ok' | 'needs_api_token' | 'error';
  message?: string;
  lots: Array<{
    item_id: string;
    item_name: string;
    start_price: number;
    buyout_price: number;
    amount: number;
    end_time: string;
  }>;
}

export interface ExboApiCharacterResult {
  status: 'ok' | 'needs_api_token' | 'error';
  message?: string;
  profile?: {
    name: string;
    faction: string;
    clan: string;
    playtime_hours: number;
    kd: number;
    kills: number;
    deaths: number;
    last_login: string;
  };
}
