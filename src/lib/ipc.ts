import { invoke } from '@tauri-apps/api/core';
import { listen, type UnlistenFn } from '@tauri-apps/api/event';
import type {
  AppConfig,
  AppInfo,
  AttachmentItem,
  BarterTarget,
  BarterTreeResult,
  BuildCalcResult,
  BuildInput,
  CategoryEntry,
  CellState,
  DbMeta,
  DiagnosticsResult,
  EconomyResult,
  ExboApiAuctionResult,
  ExboApiCharacterResult,
  GameMode,
  HideoutRecipe,
  ItemDetail,
  ItemSummary,
  Language,
  MapPreset,
  MapState,
  MemoryStats,
  ModuleCalcResult,
  PatternAnalysis,
  PdaFormatResult,
  SavedBuild,
  SensitivityResult,
  SnowmanLiveState,
  SolveResult,
  StatsResponse,
  TierList,
  TtkInput,
  TtkResult,
  UpdateInfo,
  UpdateProgress,
  UpgradeCalcResult,
} from '../types/ipc';
import {
  DEFAULT_CONFIG,
  MOCK_APP_INFO,
  MOCK_ATTACHMENTS,
  MOCK_BARTER_TARGETS,
  MOCK_CATEGORIES,
  MOCK_DB_META,
  MOCK_DIAGNOSTICS,
  MOCK_EFFECT_LABELS,
  MOCK_HIDEOUT_RECIPES,
  MOCK_ITEMS,
  MOCK_MAP_STATE,
  MOCK_MEMORY,
  MOCK_PATTERNS,
  MOCK_SAVED_BUILDS,
  MOCK_STATS,
  MOCK_TIER_LISTS,
  createInitialSnowmanLive,
  mockCalcBarterTree,
  mockCalcBuild,
  mockCalcEconomy,
  mockCalcModules,
  mockCalcSensitivity,
  mockCalcTtk,
  mockCalcUpgrade,
  mockItemDetail,
  mockSolveBoard,
  toItemSummary,
} from './mockData';

export function isTauriEnv(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

// Local preview state when running outside Tauri (vite dev / headless screenshots)
const previewLanguage = new URLSearchParams(window.location.search).get('lang') as Language | null;
let mockConfig: AppConfig = { ...DEFAULT_CONFIG, language: previewLanguage ?? DEFAULT_CONFIG.language };
let mockLive: SnowmanLiveState = createInitialSnowmanLive();
let mockMap: MapState = { ...MOCK_MAP_STATE };
let mockBuilds: SavedBuild[] = [...MOCK_SAVED_BUILDS];
let mockTiers: TierList[] = [...MOCK_TIER_LISTS];
let mockStats: StatsResponse = JSON.parse(JSON.stringify(MOCK_STATS)) as StatsResponse;

async function call<T>(cmd: string, args: Record<string, unknown> | undefined, fallback: () => T | Promise<T>): Promise<T> {
  if (isTauriEnv()) {
    return invoke<T>(cmd, args);
  }
  return await fallback();
}

export const api = {
  // --- System ---
  getAppInfo: () =>
    call<AppInfo>('get_app_info', undefined, () => ({ ...MOCK_APP_INFO, is_tauri: false })),

  getConfig: () =>
    call<AppConfig>('get_config', undefined, () => ({ ...mockConfig })),

  saveConfig: (config: AppConfig) =>
    call<AppConfig>('save_config', { config }, () => {
      mockConfig = { ...config };
      mockMap = {
        ...mockMap,
        url: config.map_url,
        preset: config.map_preset,
        opacity: config.map_opacity,
        click_through: config.map_click_through,
        compact_css: config.map_compact_css,
        exclude_capture: config.map_exclude_capture,
        auto_unload_minutes: config.map_auto_unload_minutes,
      };
      return { ...mockConfig };
    }),

  runDiagnostics: () =>
    call<DiagnosticsResult>('run_diagnostics', undefined, () => ({ ...MOCK_DIAGNOSTICS })),

  checkUpdates: () =>
    call<UpdateInfo | null>('check_updates', undefined, () => null),

  downloadUpdate: (info: UpdateInfo) =>
    call<string>('download_update', { info }, () => 'mock_update_downloaded.zip'),

  applyUpdate: (archivePath: string) =>
    call<boolean>('apply_update', { archivePath }, () => true),

  createBugReport: (description: string) =>
    call<{ zip_path: string; issue_url: string }>('create_bug_report', { description }, () => ({
      zip_path: 'data/logs/diagnostic_bundle_v1.0.0.zip',
      issue_url: 'https://github.com/taransacha-oss/skhron/issues/new?template=bug_report.yml',
    })),

  getMemoryStats: () =>
    call<MemoryStats>('get_memory_stats', undefined, () => ({
      ...MOCK_MEMORY,
      map_engine_loaded: mockMap.loaded,
      process_rss_mb: mockMap.loaded ? 68.2 : 18.4,
    })),

  openExternalUrl: (url: string) =>
    call<void>('open_external_url', { url }, () => {
      if (typeof window !== 'undefined') window.open(url, '_blank', 'noopener,noreferrer');
    }),

  // --- Snowman ---
  snowmanSolve: (cells: CellState[], useAdaptivePrior?: boolean) =>
    call<SolveResult>('snowman_solve', { cells, useAdaptivePrior }, () => {
      const solve = mockSolveBoard(cells);
      mockLive = { ...mockLive, board: [...cells], solve };
      return solve;
    }),

  snowmanGetLiveState: () =>
    call<SnowmanLiveState>('snowman_get_live_state', undefined, () => ({ ...mockLive })),

  snowmanResetBoard: () =>
    call<SnowmanLiveState>('snowman_reset_board', undefined, () => {
      const empty = new Array<CellState>(30).fill('unknown');
      mockLive = { ...mockLive, board: empty, solve: mockSolveBoard(empty) };
      return { ...mockLive };
    }),

  snowmanSetPaused: (paused: boolean) =>
    call<SnowmanLiveState>('snowman_set_paused', { paused }, () => {
      mockLive = { ...mockLive, paused, cv_status: paused ? 'sleeping' : 'active' };
      return { ...mockLive };
    }),

  snowmanTriggerAutodetect: () =>
    call<{ detected: boolean; message: string }>('snowman_trigger_autodetect', undefined, () => {
      mockLive = { ...mockLive, calibrated: true, cv_status: 'active' };
      return { detected: true, message: 'Сетка 5x6 определена автоматически (1920x1080)' };
    }),

  snowmanStartCalibrator: () =>
    call<{ started: boolean; message: string }>('snowman_start_calibrator', undefined, () => ({
      started: true,
      message: 'Калибратор F9 запущен (в Tauri открывается нативное окно рамки)',
    })),

  snowmanGetStats: (modeFilter?: string) =>
    call<StatsResponse>('snowman_get_stats', { modeFilter }, () => {
      if (!modeFilter || modeFilter === 'all') return mockStats;
      return {
        ...mockStats,
        history: mockStats.history.filter((h) => h.mode === modeFilter),
      };
    }),

  snowmanClearStats: () =>
    call<boolean>('snowman_clear_stats', undefined, () => {
      mockStats = {
        ...mockStats,
        summary: {
          total_cards: 0,
          snowman_cards: 0,
          turbovik_cards: 0,
          total_clicks: 0,
          total_coals_spent: 0,
          avg_clicks_per_card: 0,
          best_card_clicks: 0,
          worst_card_clicks: 0,
          coals_saved_vs_random: 0,
          coals_saved_vs_diamond: 0,
        },
        drops: { total: 0, yellow: 0, green: 0, blue: 0, unknown: 0 },
        detailed: {
          ...mockStats.detailed,
          clicks_histogram: {},
          recent_clicks: [],
          rolling_avg: [],
        },
        history: [],
      };
      return true;
    }),

  snowmanExportStatsCsv: () =>
    call<string>('snowman_export_stats_csv', undefined, () => {
      const rows = ['timestamp,mode,clicks,coals,duration_sec,source'];
      for (const h of mockStats.history) {
        rows.push(`${h.timestamp},${h.mode},${h.clicks_used},${h.coals_spent},${h.duration_sec},${h.source}`);
      }
      return rows.join('\n');
    }),

  snowmanGetPatterns: () =>
    call<PatternAnalysis>('snowman_get_patterns', undefined, () => ({ ...MOCK_PATTERNS })),

  snowmanSetGameMode: (mode: GameMode) =>
    call<SnowmanLiveState>('snowman_set_game_mode', { mode }, () => {
      mockConfig = { ...mockConfig, game_mode: mode };
      mockLive = {
        ...mockLive,
        game_mode: mode,
        detected_mode: mode === 'snowman' ? 'snowman' : 'turbovik',
      };
      return { ...mockLive };
    }),

  snowmanSetSafeMode: (enabled: boolean) =>
    call<SnowmanLiveState>('snowman_set_safe_mode', { enabled }, () => {
      mockConfig = { ...mockConfig, safe_manual_mode: enabled };
      mockLive = {
        ...mockLive,
        safe_manual_mode: enabled,
        cv_status: enabled ? 'manual' : 'active',
      };
      return { ...mockLive };
    }),

  // --- EXBO DB & Calculators ---
  dbGetMeta: () =>
    call<DbMeta>('db_get_meta', undefined, () => ({ ...MOCK_DB_META })),

  dbSyncFromGithub: () =>
    call<DbMeta>('db_sync_from_github', undefined, () => ({
      ...MOCK_DB_META,
      synced_at: new Date().toISOString().replace('T', ' ').slice(0, 16) + ' UTC',
    })),

  dbSearchItems: (query: string, category?: string, rank?: string, limit = 60) =>
    call<ItemSummary[]>('db_search_items', { query, category: category || null, rank: rank || null, limit }, () => {
      const q = query.trim().toLowerCase().replace(/ё/g, 'е');
      return MOCK_ITEMS.filter((item) => {
        const folder = category?.replace('@', '').replace('gear', 'armor').replace('storage', 'containers');
        if (folder && folder !== 'all' && !item.category.startsWith(folder)) return false;
        if (rank && rank !== 'all' && item.rank !== rank) return false;
        if (!q) return true;
        const hay = `${item.name} ${item.category_label} ${item.id}`.toLowerCase().replace(/ё/g, 'е');
        return hay.includes(q);
      })
        .slice(0, limit)
        .map(toItemSummary);
    }),

  /** `level` is the upgrade from 0 to 15, `quality` is the artifact quality in percent. */
  dbGetItem: (id: string, level = 0, quality = 100) =>
    call<ItemDetail | null>('db_get_item', { id, level, quality }, () => mockItemDetail(id, level, quality)),

  dbListCategories: () => call<CategoryEntry[]>('db_list_categories', undefined, () => MOCK_CATEGORIES),

  calcBuild: (input: BuildInput) =>
    call<BuildCalcResult>('calc_build', { input }, () => mockCalcBuild(input)),

  listSavedBuilds: () =>
    call<SavedBuild[]>('list_saved_builds', undefined, () => [...mockBuilds]),

  saveBuild: (name: string, input: BuildInput) =>
    call<SavedBuild>('save_build', { name, input }, () => {
      const calc = mockCalcBuild(input);
      const item: SavedBuild = {
        id: `bld_${Date.now()}`,
        name: name.trim() || 'Новая сборка',
        updated_at: new Date().toISOString().replace('T', ' ').slice(0, 16),
        input,
        summary_ehp: calc.ehp,
        summary_br: calc.bullet_resistance,
        summary_speed: calc.speed_pct,
      };
      mockBuilds = [item, ...mockBuilds];
      return item;
    }),

  deleteBuild: (id: string) =>
    call<boolean>('delete_build', { id }, () => {
      mockBuilds = mockBuilds.filter((b) => b.id !== id);
      return true;
    }),

  calcTtk: (input: TtkInput) =>
    call<TtkResult>('calc_ttk', { input }, () => mockCalcTtk(input)),

  getCompatibleAttachments: (weaponId: string) =>
    call<AttachmentItem[]>('get_compatible_attachments', { weaponId }, () =>
      MOCK_ATTACHMENTS.map(({ modifiers, ...a }) => ({
        ...a,
        effects: Object.entries(modifiers)
          .filter(([key]) => key in MOCK_EFFECT_LABELS)
          .map(([key, v]) => `${MOCK_EFFECT_LABELS[key]} ${v > 0 ? '+' : ''}${v}%`),
      })),
    ),

  calcModules: (weaponId: string, attachmentIds: string[]) =>
    call<ModuleCalcResult>('calc_modules', { weaponId, attachmentIds }, () => mockCalcModules(weaponId, attachmentIds)),

  listBarterTargets: (settlement?: string) =>
    call<BarterTarget[]>('list_barter_targets', { settlement: settlement || null }, () =>
      settlement && settlement !== 'all'
        ? MOCK_BARTER_TARGETS.filter((t) => t.settlement === settlement)
        : [...MOCK_BARTER_TARGETS],
    ),

  calcBarterTree: (targetId: string, ownedItemIds: string[]) =>
    call<BarterTreeResult>('calc_barter_tree', { targetId, ownedItemIds }, () =>
      mockCalcBarterTree(targetId, ownedItemIds),
    ),

  listHideoutRecipes: () =>
    call<HideoutRecipe[]>('list_hideout_recipes', undefined, () => [...MOCK_HIDEOUT_RECIPES]),

  calcUpgrade: (fromLevel: number, toLevel: number, kind: 'gear' | 'artifact', toolPrice: number, partPrice: number) =>
    call<UpgradeCalcResult>('calc_upgrade', { fromLevel, toLevel, kind, toolPrice, partPrice }, () =>
      mockCalcUpgrade(fromLevel, toLevel, kind, toolPrice, partPrice),
    ),

  calcSensitivity: (game: string, sens: number, dpi: number) =>
    call<SensitivityResult>('calc_sensitivity', { game, sens, dpi }, () => mockCalcSensitivity(game, sens, dpi)),

  formatPdaText: (segments: Array<{ text: string; color?: string }>) =>
    call<PdaFormatResult>('format_pda_text', { segments }, () => {
      const raw = segments.map((s) => (s.color ? `<color=${s.color}>${s.text}</color>` : s.text)).join('');
      const plain = segments.map((s) => s.text).join('');
      return { raw_tagged: raw, plain_text: plain, char_count: plain.length };
    }),

  calcBattlepass: (params: Record<string, number>) =>
    call<EconomyResult>('calc_battlepass', { params }, () => mockCalcEconomy('battlepass', params)),

  calcArsenal: (params: Record<string, number>) =>
    call<EconomyResult>('calc_arsenal', { params }, () => mockCalcEconomy('arsenal', params)),

  calcDonate: (params: Record<string, number>) =>
    call<EconomyResult>('calc_donate', { params }, () => mockCalcEconomy('donate', params)),

  listTierLists: () =>
    call<TierList[]>('list_tier_lists', undefined, () => [...mockTiers]),

  saveTierList: (tierList: TierList) =>
    call<TierList>('save_tier_list', { tierList }, () => {
      const idx = mockTiers.findIndex((t) => t.id === tierList.id);
      if (idx >= 0) mockTiers[idx] = tierList;
      else mockTiers = [tierList, ...mockTiers];
      return tierList;
    }),

  deleteTierList: (id: string) =>
    call<boolean>('delete_tier_list', { id }, () => {
      mockTiers = mockTiers.filter((t) => t.id !== id);
      return true;
    }),

  /** Without a region the one from the settings is used. */
  exboApiAuction: (itemId: string, region?: string) =>
    call<ExboApiAuctionResult>('exbo_api_auction', { itemId, region }, () => {
      if (!mockConfig.exbo_api_token.trim()) {
        return {
          status: 'needs_api_token',
          message: 'Укажите официальный EXBO Public API App Token в Настройках для живого запроса аукциона.',
          lots: [],
        };
      }
      return {
        status: 'ok',
        lots: [
          { item_id: itemId, item_name: 'АК-15', start_price: 8500000, buyout_price: 9200000, amount: 1, end_time: '4ч 12м' },
          { item_id: itemId, item_name: 'АК-15', start_price: 8800000, buyout_price: 9450000, amount: 1, end_time: '11ч 40м' },
        ],
      };
    }),

  exboApiCharacter: (name: string, region?: string) =>
    call<ExboApiCharacterResult>('exbo_api_character', { name, region }, () => {
      if (!mockConfig.exbo_api_token.trim()) {
        return {
          status: 'needs_api_token',
          message: 'Укажите официальный EXBO Public API App Token в Настройках для поиска профилей игроков.',
        };
      }
      return {
        status: 'ok',
        profile: {
          name,
          faction: 'Рубеж',
          clan: 'Северный Корпус',
          playtime_hours: 1240,
          kd: 1.84,
          kills: 6420,
          deaths: 3489,
          last_login: 'Сегодня, 15:20',
        },
      };
    }),

  // --- Map Controller ---
  mapGetState: () =>
    call<MapState>('map_get_state', undefined, () => ({ ...mockMap })),

  mapToggle: () =>
    call<MapState>('map_toggle', undefined, () => {
      mockMap = { ...mockMap, visible: !mockMap.visible, loaded: true };
      return { ...mockMap };
    }),

  mapSetClickThrough: (enabled: boolean) =>
    call<MapState>('map_set_click_through', { enabled }, () => {
      mockMap = { ...mockMap, click_through: enabled };
      return { ...mockMap };
    }),

  mapApplyPreset: (preset: MapPreset) =>
    call<MapState>('map_apply_preset', { preset }, () => {
      mockMap = { ...mockMap, preset };
      return { ...mockMap };
    }),

  mapSetOpacity: (opacity: number) =>
    call<MapState>('map_set_opacity', { opacity }, () => {
      mockMap = { ...mockMap, opacity };
      return { ...mockMap };
    }),

  mapSetUrl: (url: string) =>
    call<MapState>('map_set_url', { url }, () => {
      mockMap = { ...mockMap, url };
      return { ...mockMap };
    }),

  mapUnloadEngine: () =>
    call<MapState>('map_unload_engine', undefined, () => {
      mockMap = { ...mockMap, visible: false, loaded: false };
      return { ...mockMap };
    }),
};

// Event subscriptions with safe no-op fallback outside Tauri
export async function subscribeEvent<T>(eventName: string, handler: (payload: T) => void): Promise<UnlistenFn> {
  if (!isTauriEnv()) {
    return () => {};
  }
  return listen<T>(eventName, (ev) => handler(ev.payload));
}

export type { UpdateProgress };
