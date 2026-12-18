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
  HideoutRecipe,
  ItemDetail,
  ItemRef,
  ItemSummary,
  MapState,
  MemoryStats,
  ModuleCalcResult,
  PatternAnalysis,
  SavedBuild,
  SensitivityResult,
  SnowmanLiveState,
  SolveResult,
  StatsResponse,
  TierList,
  TtkInput,
  TtkPoint,
  TtkResult,
  UpgradeCalcResult,
} from '../types/ipc';

export const DEFAULT_CONFIG: AppConfig = {
  server: 'ru',
  language: 'ru',
  item_names: 'auto',
  hotkeys: {
    reset_card: 'F6',
    toggle_minimal: 'F7',
    toggle_overlay: 'F8',
    calibrate: 'F9',
    toggle_panel: 'F10',
    toggle_map: 'Alt+M',
    toggle_map_clickthrough: 'Alt+Shift+M',
  },
  capture_fps: 4.5,
  auto_hide: true,
  auto_detect_enabled: true,
  minimal_mode: false,
  overlay_opacity: 0.94,
  game_mode: 'auto',
  show_runner_up: true,
  show_zero_markers: true,
  sound_alerts: false,
  use_adaptive_prior: false,
  adaptive_prior_alpha: 30,
  theme: 'winter',
  safe_manual_mode: false,
  check_updates_on_startup: true,
  skipped_version: '',
  onboarding_completed: true,
  snowfall_enabled: true,
  snowfall_intensity: 'light',
  sleep_when_game_closed: true,
  map_url: 'https://stalzone.wiki/maps',
  map_preset: 'pda_center',
  map_opacity: 0.9,
  map_click_through: false,
  map_exclude_capture: false,
  map_compact_css: true,
  map_auto_unload_minutes: 5,
  ultra_light_tray: true,
  sidebar_collapsed: false,
  exbo_api_token: '',
  last_db_sync: '2026-12-17T14:00:00Z',
};

export const MOCK_APP_INFO: AppInfo = {
  name: 'Skhron',
  version: '1.0.0',
  repo: 'taransacha-oss/skhron',
  is_tauri: false,
  data_dir: 'APP_DIR/data',
  db_items_count: 2415,
};

export const MOCK_DB_META: DbMeta = {
  items_count: 2415,
  barter_settlements: 14,
  hideout_recipes: 386,
  commit_sha: 'a4f92c1',
  synced_at: '2026-12-17 14:10 UTC',
  load_time_ms: 9.4,
  snapshot_size_kb: 2480,
  realm: 'ru',
};

/** Official EXBO icon, loaded straight from GitHub in the browser preview. */
const icon = (path: string) =>
  `https://raw.githubusercontent.com/EXBO-Studio/stalzone-database/main/ru/icons/${path}`;

/** The calculators below need plain numbers, which the real backend keeps to itself. */
interface MockItem extends ItemSummary {
  description: string;
  stats: Array<{ key: string; label: string; value: string; numeric?: number; group?: string }>;
  raw_stats: Record<string, number>;
}

export const MOCK_ITEMS: MockItem[] = [
  {
    id: '6wr5j',
    name: 'АК-15',
    category: 'weapon/assault_rifle',
    category_label: 'Штурмовые винтовки',
    rank: 'MASTER',
    icon_url: icon('weapon/assault_rifle/6wr5j.png'),
    weight: 3.65,
    primary_metric: '52.4 урон · 700 RPM',
    description: 'Штурмовая винтовка под патрон 7.62x39 мм с высоким пробивным потенциалом на средних дистанциях.',
    stats: [
      { key: 'damage', label: 'Урон (ближ.)', value: '52.4', numeric: 52.4, group: 'Огневые' },
      { key: 'end_damage', label: 'Урон (даль.)', value: '39.8', numeric: 39.8, group: 'Огневые' },
      { key: 'rof', label: 'Скорострельность', value: '700 выстр/мин', numeric: 700, group: 'Огневые' },
      { key: 'clip', label: 'Магазин', value: '30', numeric: 30, group: 'Огневые' },
      { key: 'reload', label: 'Перезарядка', value: '2.65 с', numeric: 2.65, group: 'Эргономика' },
      { key: 'recoil', label: 'Отдача', value: '0.52°', numeric: 0.52, group: 'Эргономика' },
      { key: 'spread', label: 'Разброс', value: '0.31°', numeric: 0.31, group: 'Эргономика' },
      { key: 'weight', label: 'Вес', value: '3.65 кг', numeric: 3.65, group: 'Общие' },
    ],
    raw_stats: {
      damage: 52.4,
      end_damage: 39.8,
      damage_dec_start: 18,
      damage_dec_end: 78,
      rof: 700,
      clip: 30,
      reload: 2.65,
      recoil: 0.52,
      h_recoil: 0.24,
      spread: 0.31,
      hip_spread: 2.8,
      aim_switch: 0.24,
      draw_time: 0.65,
      weight: 3.65,
      head_mult: 1.4,
    },
  },
  {
    id: 'wjo4p',
    name: 'А-545',
    category: 'weapon/assault_rifle',
    category_label: 'Штурмовые винтовки',
    rank: 'MASTER',
    icon_url: icon('weapon/assault_rifle/wjo4p.png'),
    weight: 3.4,
    primary_metric: '37.2 урон · 900 RPM',
    description: 'Сбалансированный автомат с высокой скорострельностью и мягкой отдачей для ближнего боя.',
    stats: [
      { key: 'damage', label: 'Урон (ближ.)', value: '37.2', numeric: 37.2, group: 'Огневые' },
      { key: 'end_damage', label: 'Урон (даль.)', value: '26.5', numeric: 26.5, group: 'Огневые' },
      { key: 'rof', label: 'Скорострельность', value: '900 выстр/мин', numeric: 900, group: 'Огневые' },
      { key: 'clip', label: 'Магазин', value: '30', numeric: 30, group: 'Огневые' },
      { key: 'reload', label: 'Перезарядка', value: '2.40 с', numeric: 2.4, group: 'Эргономика' },
      { key: 'recoil', label: 'Отдача', value: '0.39°', numeric: 0.39, group: 'Эргономика' },
      { key: 'spread', label: 'Разброс', value: '0.28°', numeric: 0.28, group: 'Эргономика' },
      { key: 'weight', label: 'Вес', value: '3.40 кг', numeric: 3.4, group: 'Общие' },
    ],
    raw_stats: {
      damage: 37.2,
      end_damage: 26.5,
      damage_dec_start: 14,
      damage_dec_end: 65,
      rof: 900,
      clip: 30,
      reload: 2.4,
      recoil: 0.39,
      h_recoil: 0.19,
      spread: 0.28,
      hip_spread: 2.35,
      aim_switch: 0.21,
      draw_time: 0.58,
      weight: 3.4,
      head_mult: 1.4,
    },
  },
  {
    id: 'knl30',
    name: 'FN F2000 Tactical',
    category: 'weapon/assault_rifle',
    category_label: 'Штурмовые винтовки',
    rank: 'MASTER',
    icon_url: icon('weapon/assault_rifle/knl30.png'),
    weight: 3.8,
    primary_metric: '39.6 урон · 850 RPM',
    description: 'Бельгийский булл-пап с минимальной отдачей и стабильной баллистикой на средних дистанциях.',
    stats: [
      { key: 'damage', label: 'Урон (ближ.)', value: '39.6', numeric: 39.6, group: 'Огневые' },
      { key: 'end_damage', label: 'Урон (даль.)', value: '29.2', numeric: 29.2, group: 'Огневые' },
      { key: 'rof', label: 'Скорострельность', value: '850 выстр/мин', numeric: 850, group: 'Огневые' },
      { key: 'clip', label: 'Магазин', value: '30', numeric: 30, group: 'Огневые' },
      { key: 'reload', label: 'Перезарядка', value: '2.55 с', numeric: 2.55, group: 'Эргономика' },
      { key: 'recoil', label: 'Отдача', value: '0.35°', numeric: 0.35, group: 'Эргономика' },
      { key: 'spread', label: 'Разброс', value: '0.25°', numeric: 0.25, group: 'Эргономика' },
      { key: 'weight', label: 'Вес', value: '3.80 кг', numeric: 3.8, group: 'Общие' },
    ],
    raw_stats: {
      damage: 39.6,
      end_damage: 29.2,
      damage_dec_start: 16,
      damage_dec_end: 72,
      rof: 850,
      clip: 30,
      reload: 2.55,
      recoil: 0.35,
      h_recoil: 0.16,
      spread: 0.25,
      hip_spread: 2.2,
      aim_switch: 0.22,
      draw_time: 0.62,
      weight: 3.8,
      head_mult: 1.4,
    },
  },
  {
    id: 'zz2ky',
    name: 'ВСС-М «Винторез»',
    category: 'weapon/sniper_rifle',
    category_label: 'Снайперские винтовки',
    rank: 'MASTER',
    icon_url: icon('weapon/sniper_rifle/zz2ky.png'),
    weight: 3.1,
    primary_metric: '63.0 урон · 600 RPM',
    description: 'Модернизированная бесшумная снайперская винтовка с повышенной бронебойностью 9x39 мм.',
    stats: [
      { key: 'damage', label: 'Урон (ближ.)', value: '63.0', numeric: 63.0, group: 'Огневые' },
      { key: 'end_damage', label: 'Урон (даль.)', value: '51.5', numeric: 51.5, group: 'Огневые' },
      { key: 'rof', label: 'Скорострельность', value: '600 выстр/мин', numeric: 600, group: 'Огневые' },
      { key: 'clip', label: 'Магазин', value: '20', numeric: 20, group: 'Огневые' },
      { key: 'reload', label: 'Перезарядка', value: '2.35 с', numeric: 2.35, group: 'Эргономика' },
      { key: 'recoil', label: 'Отдача', value: '0.44°', numeric: 0.44, group: 'Эргономика' },
      { key: 'spread', label: 'Разброс', value: '0.16°', numeric: 0.16, group: 'Эргономика' },
      { key: 'weight', label: 'Вес', value: '3.10 кг', numeric: 3.1, group: 'Общие' },
    ],
    raw_stats: {
      damage: 63.0,
      end_damage: 51.5,
      damage_dec_start: 28,
      damage_dec_end: 105,
      rof: 600,
      clip: 20,
      reload: 2.35,
      recoil: 0.44,
      h_recoil: 0.17,
      spread: 0.16,
      hip_spread: 2.6,
      aim_switch: 0.25,
      draw_time: 0.6,
      weight: 3.1,
      head_mult: 1.5,
    },
  },
  {
    id: '4ql1r',
    name: 'Бронекостюм «Центурион»',
    category: 'armor/combat',
    category_label: 'Боевая броня',
    rank: 'MASTER',
    icon_url: icon('armor/combat/4ql1r.png'),
    weight: 21.5,
    primary_metric: '326 пулестойкость',
    description: 'Тяжелый боевой экзоскелет с максимальной пулестойкостью для штурмовых операций.',
    stats: [
      { key: 'bullet_res', label: 'Пулестойкость', value: '326', numeric: 326, group: 'Защита' },
      { key: 'laceration', label: 'Защита от разрыва', value: '188', numeric: 188, group: 'Защита' },
      { key: 'speed', label: 'Скорость передвижения', value: '-4.0%', numeric: -4, group: 'Мобильность' },
      { key: 'carry_weight', label: 'Переносимый вес', value: '+32 кг', numeric: 32, group: 'Мобильность' },
      { key: 'rad_prot', label: 'Радиация', value: '200', numeric: 200, group: 'Аномалии' },
      { key: 'bio_prot', label: 'Биозаражение', value: '100', numeric: 100, group: 'Аномалии' },
    ],
    raw_stats: {
      bullet_res: 326,
      speed: -4,
      carry_weight: 32,
      rad_prot: 200,
      bio_prot: 100,
      psy_prot: 100,
      thermal_prot: 100,
      frost_prot: 100,
    },
  },
  {
    id: 'm06k2',
    name: 'Бронекостюм «Скиф-5»',
    category: 'armor/combined',
    category_label: 'Комбинированная броня',
    rank: 'MASTER',
    icon_url: icon('armor/combined/m06k2.png'),
    weight: 14.2,
    primary_metric: '258 пулестойкость',
    description: 'Универсальный комбинированный бронекостюм с отличной подвижностью и защитой от заражений.',
    stats: [
      { key: 'bullet_res', label: 'Пулестойкость', value: '258', numeric: 258, group: 'Защита' },
      { key: 'laceration', label: 'Защита от разрыва', value: '215', numeric: 215, group: 'Защита' },
      { key: 'speed', label: 'Скорость передвижения', value: '+2.0%', numeric: 2, group: 'Мобильность' },
      { key: 'carry_weight', label: 'Переносимый вес', value: '+18 кг', numeric: 18, group: 'Мобильность' },
      { key: 'rad_prot', label: 'Радиация', value: '300', numeric: 300, group: 'Аномалии' },
      { key: 'bio_prot', label: 'Биозаражение', value: '300', numeric: 300, group: 'Аномалии' },
    ],
    raw_stats: {
      bullet_res: 258,
      speed: 2,
      carry_weight: 18,
      rad_prot: 300,
      bio_prot: 300,
      psy_prot: 200,
      thermal_prot: 200,
      frost_prot: 200,
    },
  },
  {
    id: '2ovr0',
    name: 'Комбинезон «Сатурн»',
    category: 'armor/scientist',
    category_label: 'Научная броня',
    rank: 'MASTER',
    icon_url: icon('armor/scientist/2ovr0.png'),
    weight: 11.4,
    primary_metric: '400 защита заражений',
    description: 'Замкнутая система дыхания для работы в зонах 4-го уровня радиации, био и пси-заражения.',
    stats: [
      { key: 'bullet_res', label: 'Пулестойкость', value: '198', numeric: 198, group: 'Защита' },
      { key: 'speed', label: 'Скорость передвижения', value: '+3.0%', numeric: 3, group: 'Мобильность' },
      { key: 'rad_prot', label: 'Радиация', value: '400', numeric: 400, group: 'Аномалии' },
      { key: 'bio_prot', label: 'Биозаражение', value: '400', numeric: 400, group: 'Аномалии' },
      { key: 'psy_prot', label: 'Пси-излучение', value: '400', numeric: 400, group: 'Аномалии' },
    ],
    raw_stats: {
      bullet_res: 198,
      speed: 3,
      carry_weight: 12,
      rad_prot: 400,
      bio_prot: 400,
      psy_prot: 400,
      thermal_prot: 400,
      frost_prot: 300,
    },
  },
  {
    id: 'g35n',
    name: 'Контейнер «Берлога-6»',
    category: 'containers',
    category_label: 'Контейнеры',
    rank: 'MASTER',
    icon_url: icon('containers/g35n.png'),
    weight: 4.5,
    primary_metric: '6 слотов · 60% внутр. защита',
    description: 'Вместительный тактический контейнер на 6 артефактов с высокой экранировкой заражений.',
    stats: [
      { key: 'slots', label: 'Вместимость', value: '6 слотов', numeric: 6, group: 'Контейнер' },
      { key: 'inner_protection', label: 'Внутренняя защита', value: '60%', numeric: 60, group: 'Контейнер' },
      { key: 'effectiveness', label: 'Эффективность', value: '100%', numeric: 100, group: 'Контейнер' },
      { key: 'speed', label: 'Скорость', value: '-2.0%', numeric: -2, group: 'Мобильность' },
    ],
    raw_stats: { slots: 6, inner_protection: 60, effectiveness: 100, speed: -2 },
  },
  {
    id: 'p92d',
    name: 'Контейнер «Улей»',
    category: 'containers',
    category_label: 'Контейнеры',
    rank: 'MASTER',
    icon_url: icon('containers/p92d.png'),
    weight: 3.1,
    primary_metric: '5 слотов · 80% внутр. защита',
    description: 'Компактный контейнер для тяжелых боевых сборок без штрафа к скорости.',
    stats: [
      { key: 'slots', label: 'Вместимость', value: '5 слотов', numeric: 5, group: 'Контейнер' },
      { key: 'inner_protection', label: 'Внутренняя защита', value: '80%', numeric: 80, group: 'Контейнер' },
      { key: 'effectiveness', label: 'Эффективность', value: '100%', numeric: 100, group: 'Контейнер' },
      { key: 'speed', label: 'Скорость', value: '0%', numeric: 0, group: 'Мобильность' },
    ],
    raw_stats: { slots: 5, inner_protection: 80, effectiveness: 100, speed: 0 },
  },
  {
    id: 'y5w3',
    name: 'Призма',
    category: 'artefact/electrophysical',
    category_label: 'Артефакты',
    rank: 'DEFAULT',
    icon_url: icon('artefact/electrophysical/y5w3.png'),
    weight: 0.7,
    primary_metric: '+34.5 пулестойкость',
    description: 'Кристаллическое образование электрофизической природы, значительно усиливающее баллистическую защиту.',
    stats: [
      { key: 'bullet_res', label: 'Пулестойкость', value: '+34.5', numeric: 34.5, group: 'Свойства' },
      { key: 'radiation', label: 'Радиация', value: '+1.65', numeric: 1.65, group: 'Заражения' },
      { key: 'bio', label: 'Биозаражение', value: '+0.85', numeric: 0.85, group: 'Заражения' },
    ],
    raw_stats: { bullet_res: 34.5, vitality: 0, speed: 0, radiation: 1.65, bio: 0.85, psy: 0, thermal: 0, frost: 0 },
  },
  {
    id: '5rwq',
    name: 'Осколок',
    category: 'artefact/biochemical',
    category_label: 'Артефакты',
    rank: 'DEFAULT',
    icon_url: icon('artefact/electrophysical/5rwq.png'),
    weight: 0.65,
    primary_metric: '+6.2% живучесть · +14% отхил',
    description: 'Биохимический артефакт, стимулирующий регенерацию и общую живучесть носителя.',
    stats: [
      { key: 'vitality', label: 'Живучесть', value: '+6.2%', numeric: 6.2, group: 'Свойства' },
      { key: 'healing', label: 'Эффективность лечения', value: '+14.0%', numeric: 14, group: 'Свойства' },
      { key: 'bio', label: 'Биозаражение', value: '+1.40', numeric: 1.4, group: 'Заражения' },
    ],
    raw_stats: { bullet_res: 0, vitality: 6.2, healing: 14, speed: 0, radiation: 0, bio: 1.4, psy: 0, thermal: 0, frost: 0 },
  },
  {
    id: 'kqgy',
    name: 'Браслет',
    category: 'artefact/electrophysical',
    category_label: 'Артефакты',
    rank: 'DEFAULT',
    icon_url: icon('artefact/gravity/kqgy.png'),
    weight: 0.45,
    primary_metric: '+5.8% скорость · +16% выносливость',
    description: 'Электрофизический артефакт для мобильных сборок и быстрого перемещения по Северу.',
    stats: [
      { key: 'speed', label: 'Скорость передвижения', value: '+5.8%', numeric: 5.8, group: 'Свойства' },
      { key: 'stamina', label: 'Восст. выносливости', value: '+16.5%', numeric: 16.5, group: 'Свойства' },
      { key: 'psy', label: 'Пси-излучение', value: '+1.20', numeric: 1.2, group: 'Заражения' },
    ],
    raw_stats: { bullet_res: 0, vitality: 0, speed: 5.8, stamina: 16.5, radiation: 0, bio: 0, psy: 1.2, thermal: 0, frost: 0 },
  },
  {
    id: 'wg53',
    name: 'Атом',
    category: 'artefact/gravity',
    category_label: 'Артефакты',
    rank: 'DEFAULT',
    icon_url: icon('artefact/electrophysical/wg53.png'),
    weight: 0.8,
    primary_metric: '-2.65 рад/био/пси · +4.2% вын.',
    description: 'Контр-артефакт высшего класса, нейтрализующий широкий спектр заражений внутри контейнера.',
    stats: [
      { key: 'radiation', label: 'Радиация', value: '-2.65', numeric: -2.65, group: 'Контр-эффект' },
      { key: 'bio', label: 'Биозаражение', value: '-2.20', numeric: -2.2, group: 'Контр-эффект' },
      { key: 'psy', label: 'Пси-излучение', value: '-1.90', numeric: -1.9, group: 'Контр-эффект' },
      { key: 'vitality', label: 'Живучесть', value: '+2.4%', numeric: 2.4, group: 'Свойства' },
    ],
    raw_stats: { bullet_res: 0, vitality: 2.4, speed: 1.2, stamina: 4.2, radiation: -2.65, bio: -2.2, psy: -1.9, thermal: -1.4, frost: 0 },
  },
  {
    id: 'qoq6',
    name: 'Солнце',
    category: 'artefact/thermal',
    category_label: 'Артефакты',
    rank: 'DEFAULT',
    icon_url: icon('artefact/thermal/qoq6.png'),
    weight: 0.55,
    primary_metric: '+4.8% живучесть · +12 пулестойкость',
    description: 'Термический артефакт для гибридных ПВП-сборок на живучесть и пулестойкость.',
    stats: [
      { key: 'vitality', label: 'Живучесть', value: '+4.8%', numeric: 4.8, group: 'Свойства' },
      { key: 'bullet_res', label: 'Пулестойкость', value: '+12.0', numeric: 12, group: 'Свойства' },
      { key: 'thermal', label: 'Температура', value: '+1.55', numeric: 1.55, group: 'Заражения' },
    ],
    raw_stats: { bullet_res: 12, vitality: 4.8, speed: 0, radiation: 0.4, bio: 0, psy: 0, thermal: 1.55, frost: 0 },
  },
  {
    id: 'g5np',
    name: 'Патрон 7.62 мм бронебойный',
    category: 'bullet',
    category_label: 'Патроны',
    rank: 'DEFAULT',
    icon_url: icon('bullet/g5np.png'),
    weight: 0.014,
    primary_metric: 'Бронебойность +25%',
    description: 'Бронебойный патрон калибра 7.62x39 мм для пробития тяжелой боевой брони.',
    stats: [
      { key: 'piercing', label: 'Бронебойность', value: '+25%', numeric: 25, group: 'Баллистика' },
      { key: 'damage_mult', label: 'Множитель урона', value: '1.00x', numeric: 1, group: 'Баллистика' },
    ],
    raw_stats: { piercing: 25, damage_mult: 1.0 },
  },
  {
    id: 'vdjd',
    name: 'Патрон 5.45 мм СБП',
    category: 'bullet',
    category_label: 'Патроны',
    rank: 'DEFAULT',
    icon_url: icon('bullet/vdjd.png'),
    weight: 0.011,
    primary_metric: 'Бронебойность +28%',
    description: 'Снайперско-бронебойный патрон 5.45 мм с повышенным пробитием пластин.',
    stats: [
      { key: 'piercing', label: 'Бронебойность', value: '+28%', numeric: 28, group: 'Баллистика' },
      { key: 'damage_mult', label: 'Множитель урона', value: '1.02x', numeric: 1.02, group: 'Баллистика' },
    ],
    raw_stats: { piercing: 28, damage_mult: 1.02 },
  },
];

export const MOCK_EFFECT_LABELS: Record<string, string> = {
  recoil: 'Отдача',
  h_recoil: 'Отдача в стороны',
  spread: 'Разброс',
  hip_spread: 'Разброс от бедра',
  aim_switch: 'Прицеливание',
  draw_time: 'Доставание',
  reload: 'Перезарядка',
};

export const MOCK_ATTACHMENTS: Array<Omit<AttachmentItem, 'effects'> & { modifiers: Record<string, number> }> = [
  { id: 'qjwj9', name: 'Пламегаситель Lantac Dragon 7.62', slot: 'Дуло', rank: 'MASTER', icon_url: icon('attachment/barrel/qjwj9.png'), modifiers: { recoil: -14, h_recoil: -18, spread: -5, weight: 0.14 } },
  { id: '0rp9r', name: 'ПБС-1', slot: 'Дуло', rank: 'STALKER', icon_url: icon('attachment/barrel/0rp9r.png'), modifiers: { recoil: -8, h_recoil: -10, aim_switch: 6, weight: 0.38 } },
  { id: 'dm0z2', name: 'РК-2', slot: 'Цевьё / Рукоять', rank: 'MASTER', icon_url: icon('attachment/handgrips/dm0z2.png'), modifiers: { recoil: -12, h_recoil: -15, aim_switch: 5, weight: 0.16 } },
  { id: 'qjr43', name: 'Тактическая рукоятка Fortis SHIFT Vertical', slot: 'Цевьё / Рукоять', rank: 'VETERAN', icon_url: icon('attachment/handgrips/qjr43.png'), modifiers: { recoil: -8, aim_switch: -9, draw_time: -7, weight: 0.09 } },
  { id: '1rvg1', name: 'Прицел коллиматорный EoTech', slot: 'Прицел', rank: 'NEWBIE', icon_url: icon('attachment/collimator_sights/1rvg1.png'), modifiers: { spread: -4, aim_switch: -3, weight: 0.25 } },
  { id: '1rvqr', name: 'Прицел оптический Leupold', slot: 'Прицел', rank: 'NEWBIE', icon_url: icon('attachment/collimator_sights/1rvqr.png'), modifiers: { spread: -8, aim_switch: 8, weight: 0.36 } },
  { id: 'y3prz', name: 'Тактический блок AN/PEQ 15', slot: 'Тактический блок', rank: 'MASTER', icon_url: icon('attachment/other/y3prz.png'), modifiers: { hip_spread: -22, aim_switch: -4, weight: 0.18 } },
  { id: 'zz96m', name: 'Магазин 5.56 NATO PMAG', slot: 'Магазин', rank: 'STALKER', icon_url: icon('attachment/mag/zz96m.png'), modifiers: { reload: 11, aim_switch: 7, weight: 0.42 } },
];

export const MOCK_BARTER_TARGETS: BarterTarget[] = [
  { item_id: '6wr5j', name: 'АК-15', rank: 'MASTER', category: 'Штурмовые винтовки', settlement: 'База фракции (Север)', settlement_level: 7, icon_url: icon('weapon/assault_rifle/6wr5j.png') },
  { item_id: 'wjo4p', name: 'А-545', rank: 'MASTER', category: 'Штурмовые винтовки', settlement: 'База фракции (Север)', settlement_level: 7, icon_url: icon('weapon/assault_rifle/wjo4p.png') },
  { item_id: '4ql1r', name: 'Бронекостюм «Центурион»', rank: 'MASTER', category: 'Боевая броня', settlement: 'База фракции (Север)', settlement_level: 7, icon_url: icon('armor/combat/4ql1r.png') },
  { item_id: 'm06k2', name: 'Бронекостюм «Скиф-5»', rank: 'MASTER', category: 'Комбинированная броня', settlement: 'Бар «100 Рентген»', settlement_level: 7, icon_url: icon('armor/combined/m06k2.png') },
  { item_id: '2ovr0', name: 'Комбинезон «Сатурн»', rank: 'MASTER', category: 'Научная броня', settlement: 'База фракции (Север)', settlement_level: 7, icon_url: icon('armor/scientist/2ovr0.png') },
  { item_id: 'g35n', name: 'Контейнер «Берлога-6»', rank: 'MASTER', category: 'Контейнеры', settlement: 'Бар «100 Рентген»', settlement_level: 6, icon_url: icon('containers/g35n.png') },
];

export const MOCK_HIDEOUT_RECIPES: HideoutRecipe[] = [
  { id: 'h_med_sci', icon_url: icon('supply/medicine/7ly13.png'), name: 'Научная аптечка x5', station: 'Медблок', level: 4, result_item: 'Научная аптечка', result_rank: 'STALKER', result_qty: 5, energy_cost: 40, ingredients: [{ name: 'Стимулятор', rank: 'MASTER', icon_url: icon('supply/medicine/1r2yq.png'), quantity: 2 }, { name: 'Антирад', rank: 'DEFAULT', icon_url: icon('supply/medicine/y3kgz.png'), quantity: 3 }, { name: 'Спирт', rank: 'DEFAULT', icon_url: icon('supply/drink/drmwj.png'), quantity: 2 }] },
  { id: 'h_ammo_762', icon_url: icon('bullet/g5np.png'), name: 'Ящик 7.62 мм БП (300 шт.)', station: 'Верстак', level: 5, result_item: '7.62 мм БП', result_rank: 'DEFAULT', result_qty: 300, energy_cost: 65, ingredients: [{ name: 'Порох высш. сорта', rank: 'NEWBIE', icon_url: icon('misc/5n51.png'), quantity: 12 }, { name: 'Вольфрамовые сердечники', rank: 'NEWBIE', icon_url: icon('other/rj6gv.png'), quantity: 8 }, { name: 'Латунные гильзы', rank: 'STALKER', icon_url: icon('misc/gmmn.png'), quantity: 20 }] },
  { id: 'h_plate_comp', icon_url: icon('other/6gk0.png'), name: 'Композитная пластина IV', station: 'Верстак', level: 5, result_item: 'Композитная пластина IV', result_rank: 'DEFAULT', result_qty: 2, energy_cost: 55, ingredients: [{ name: 'Керамический лист', rank: 'DEFAULT', icon_url: icon('other/j3rg.png'), quantity: 4 }, { name: 'Кевларовая ткань', rank: 'VETERAN', icon_url: icon('misc/1731.png'), quantity: 6 }] },
  { id: 'h_stim_epin', icon_url: icon('supply/medicine/vjy3n.png'), name: 'Эпинефрин тактический', station: 'Химлаборатория', level: 3, result_item: 'Эпинефрин', result_rank: 'VETERAN', result_qty: 3, energy_cost: 35, ingredients: [{ name: 'Биомасса', rank: 'STALKER', icon_url: icon('misc/jowg.png'), quantity: 4 }, { name: 'Реагенты', rank: 'NEWBIE', icon_url: icon('misc/y7po.png'), quantity: 5 }] },
];

export function mockSolveBoard(board: CellState[]): SolveResult {
  const yellows = board.filter((c) => c === 'yellow').length;
  const opened = board.filter((c) => c !== 'unknown').length;
  const unknownIdx: number[] = [];
  board.forEach((c, idx) => {
    if (c === 'unknown') unknownIdx.push(idx);
  });

  // Heuristic mock probabilities shaped by green/blue neighbors so manual clicking feels realistic
  const probs = new Array<number>(30).fill(0);
  const scores: Array<{ cell: number; score: number; pY: number }> = [];
  for (let idx = 0; idx < 30; idx++) {
    if (board[idx] === 'yellow') {
      probs[idx] = 1;
      continue;
    }
    if (board[idx] !== 'unknown') {
      probs[idx] = 0;
      continue;
    }
    const r = Math.floor(idx / 6);
    const c = idx % 6;
    let weight = 1.0;
    const dirs = [
      [-1, 0],
      [1, 0],
      [0, -1],
      [0, 1],
    ];
    for (const [dr, dc] of dirs) {
      const nr = r + dr;
      const nc = c + dc;
      if (nr >= 0 && nr < 5 && nc >= 0 && nc < 6) {
        const st = board[nr * 6 + nc];
        if (st === 'green') weight += 3.2;
        if (st === 'blue') weight *= 0.08;
      }
    }
    // Prefer strong information probes near interior early on
    const centerBonus = r >= 1 && r <= 3 && c >= 1 && c <= 4 ? 0.35 : 0;
    scores.push({ cell: idx, score: weight + centerBonus, pY: weight });
  }

  const totalW = scores.reduce((acc, s) => acc + s.pY, 0) || 1;
  const remYellow = Math.max(0, 4 - yellows);
  for (const s of scores) {
    probs[s.cell] = Math.min(0.99, (s.pY / totalW) * remYellow);
  }

  scores.sort((a, b) => b.score - a.score);
  const baseEv = Math.max(0, 11.35 - opened * 0.72);
  const recs = scores.slice(0, 3).map((s, i) => {
    const pY = Number(probs[s.cell].toFixed(3));
    const rem = Math.max(0, 1 - pY);
    const pG = Number((rem * Math.min(0.75, 0.35 + pY * 0.9)).toFixed(3));
    const pB = Number(Math.max(0, 1 - pY - pG).toFixed(3));
    return {
      cell: s.cell,
      row: Math.floor(s.cell / 6),
      col: s.cell % 6,
      expected_clicks: Number((baseEv + i * 0.24).toFixed(2)),
      p_yellow: pY,
      p_green: pG,
      p_blue: pB,
      info_gain: Number((1.42 - i * 0.14).toFixed(2)),
      reason: i === 0 ? 'Макс. снижение энтропии + оптимум Беллмана' : 'Альтернативный ход',
    };
  });

  const isComplete = yellows >= 4 || unknownIdx.length === 0;
  return {
    cells: [...board],
    hypotheses_count: isComplete ? 1 : Math.max(1, Math.round(27405 / Math.pow(2.4, opened))),
    expected_remaining_clicks: isComplete ? 0 : Number(baseEv.toFixed(2)),
    recommendations: isComplete ? [] : recs,
    cell_probs: probs,
    method: opened <= 3 ? 'opening_book' : opened >= 10 ? 'exact_dp' : 'expectimax',
    solve_time_ms: opened <= 3 ? 0.03 : 0.34,
    is_complete: isComplete,
    is_consistent: true,
    yellows_found: yellows,
    clicks_made: opened,
  };
}

export function createInitialSnowmanLive(): SnowmanLiveState {
  const board = new Array<CellState>(30).fill('unknown');
  // Seed a crisp mid-game board for immediate visual clarity in preview
  board[7] = 'green';
  board[8] = 'yellow';
  board[14] = 'blue';
  board[16] = 'green';
  board[21] = 'blue';
  return {
    board,
    solve: mockSolveBoard(board),
    paused: false,
    safe_manual_mode: false,
    game_mode: 'auto',
    detected_mode: 'turbovik',
    cv_status: 'active',
    cv_fps: 4.5,
    game_window_found: true,
    calibrated: true,
  };
}

export const MOCK_STATS: StatsResponse = {
  drops: { total: 718, yellow: 256, green: 171, blue: 255, unknown: 36 },
  summary: {
    total_cards: 64,
    snowman_cards: 22,
    turbovik_cards: 42,
    total_clicks: 718,
    total_coals_spent: 4934,
    avg_clicks_per_card: 11.22,
    best_card_clicks: 6,
    worst_card_clicks: 16,
    coals_saved_vs_random: 5892,
    coals_saved_vs_diamond: 648,
  },
  detailed: {
    clicks_histogram: {
      '6': 1,
      '7': 2,
      '8': 4,
      '9': 7,
      '10': 11,
      '11': 14,
      '12': 11,
      '13': 7,
      '14': 4,
      '15': 2,
      '16': 1,
    },
    recent_clicks: [12, 10, 11, 9, 13, 11, 10, 8, 12, 11, 10, 11, 9, 12, 10, 11],
    rolling_avg: [12.0, 11.0, 11.0, 10.5, 11.0, 11.0, 10.86, 10.5, 10.67, 10.7, 10.5, 10.6, 10.4, 10.7, 10.4, 10.4],
    luck_index: 1.42,
    deviation_extra_clicks: 0.14,
    follow_rate: 94.6,
    current_streak_le11: 3,
    best_streak_le11: 7,
    avg_duration_sec: 14.8,
    cards_per_hour: 186,
  },
  history: [
    {
      timestamp: '2026-12-17 15:42:10',
      mode: 'turbovik',
      cost_per_click: 10,
      clicks_used: 10,
      coals_spent: 100,
      duration_sec: 13.4,
      source: 'live',
      yellow_cells: [2, 8, 17, 25],
      move_history: [
        { step: 1, cell: 7, result: 'green', recommended_cell: 7, ev_before: 11.35 },
        { step: 2, cell: 8, result: 'yellow', recommended_cell: 8, ev_before: 10.1 },
        { step: 3, cell: 2, result: 'yellow', recommended_cell: 2, ev_before: 8.4 },
        { step: 4, cell: 16, result: 'green', recommended_cell: 16, ev_before: 6.9 },
        { step: 5, cell: 17, result: 'yellow', recommended_cell: 17, ev_before: 5.2 },
        { step: 6, cell: 22, result: 'blue', recommended_cell: 22, ev_before: 4.1 },
        { step: 7, cell: 25, result: 'yellow', recommended_cell: 25, ev_before: 1.9 },
      ],
    },
    {
      timestamp: '2026-12-17 15:39:48',
      mode: 'turbovik',
      cost_per_click: 10,
      clicks_used: 11,
      coals_spent: 110,
      duration_sec: 15.1,
      source: 'live',
      yellow_cells: [1, 12, 19, 28],
    },
    {
      timestamp: '2026-12-17 15:36:15',
      mode: 'snowman',
      cost_per_click: 1,
      clicks_used: 9,
      coals_spent: 9,
      duration_sec: 11.8,
      source: 'live',
      yellow_cells: [4, 10, 15, 21],
    },
    {
      timestamp: '2026-12-17 15:31:02',
      mode: 'turbovik',
      cost_per_click: 10,
      clicks_used: 12,
      coals_spent: 120,
      duration_sec: 16.5,
      source: 'live',
      yellow_cells: [0, 9, 20, 29],
    },
  ],
};

export const MOCK_PATTERNS: PatternAnalysis = {
  sample_size: 64,
  cell_frequencies: [
    0.11, 0.13, 0.15, 0.12, 0.14, 0.10,
    0.12, 0.16, 0.17, 0.15, 0.13, 0.11,
    0.13, 0.15, 0.16, 0.14, 0.15, 0.12,
    0.12, 0.14, 0.15, 0.13, 0.14, 0.11,
    0.10, 0.13, 0.14, 0.12, 0.13, 0.11,
  ],
  cell_z_scores: [
    -0.6, -0.1, 0.4, -0.3, 0.2, -0.9,
    -0.3, 0.7, 1.0, 0.4, -0.1, -0.6,
    -0.1, 0.4, 0.7, 0.2, 0.4, -0.3,
    -0.3, 0.2, 0.4, -0.1, 0.2, -0.6,
    -0.9, -0.1, 0.2, -0.3, -0.1, -0.6,
  ],
  chi2_stat: 24.82,
  chi2_p_value: 0.687,
  clustering_score: 0.98,
  zone_rates: { corners: 0.105, edges: 0.128, center: 0.149 },
  consecutive_repeat_rate: 0.131,
  kfold_uniform_ev: 11.34,
  kfold_adaptive_ev: 11.36,
  verdict: 'Призы выпадают случайно, любимых ячеек нет.',
};

export function mockCalcBuild(input: BuildInput): BuildCalcResult {
  const armor = MOCK_ITEMS.find((i) => i.id === input.armor_id);
  const container = MOCK_ITEMS.find((i) => i.id === input.container_id);
  const armorUpMult = 1 + input.armor_upgrade * 0.015;
  let br = (armor?.raw_stats.bullet_res ?? 0) * armorUpMult;
  let vitality = 0;
  let speed = (armor?.raw_stats.speed ?? 0) + (container?.raw_stats.speed ?? 0);
  let stamina = 0;
  let healing = 0;
  let carry = armor?.raw_stats.carry_weight ?? 0;

  const eff = (container?.raw_stats.effectiveness ?? 100) / 100;
  const innerProt = (container?.raw_stats.inner_protection ?? 0) / 100;
  const slots = container?.raw_stats.slots ?? 6;

  const rawContam = { radiation: 0, bio: 0, psy: 0, thermal: 0, frost: 0 };

  for (const slot of input.artifacts) {
    const art = MOCK_ITEMS.find((i) => i.id === slot.item_id);
    if (!art) continue;
    const scale = (slot.quality_pct / 100) * (1 + slot.upgrade * 0.022) * eff;
    br += (art.raw_stats.bullet_res ?? 0) * scale;
    vitality += (art.raw_stats.vitality ?? 0) * scale;
    speed += (art.raw_stats.speed ?? 0) * scale;
    stamina += (art.raw_stats.stamina ?? 0) * scale;
    healing += (art.raw_stats.healing ?? 0) * scale;
    (['radiation', 'bio', 'psy', 'thermal', 'frost'] as const).forEach((k) => {
      const val = (art.raw_stats[k] ?? 0) * scale;
      rawContam[k] += val > 0 ? val * (1 - innerProt) : val;
    });
  }

  const labels: Record<'radiation' | 'bio' | 'psy' | 'thermal' | 'frost', string> = {
    radiation: 'Радиация',
    bio: 'Биозаражение',
    psy: 'Пси-излучение',
    thermal: 'Температура',
    frost: 'Холод',
  };
  const thresholds = { radiation: 0.5, bio: 0.5, psy: 0.5, thermal: 0.5, frost: 0.5 };
  const contaminations = (['radiation', 'bio', 'psy', 'thermal', 'frost'] as const).map((k) => {
    const val = Number(rawContam[k].toFixed(2));
    const thr = thresholds[k];
    return {
      key: k,
      label: labels[k],
      value: val,
      protection: armor?.raw_stats[`${k}_prot`] ?? 100,
      threshold: thr,
      overloaded: val > thr,
    };
  });

  const warnings = contaminations
    .filter((c) => c.overloaded)
    .map((c) => `Перегруз по заражению «${c.label}»: +${c.value.toFixed(2)} (порог ${c.threshold.toFixed(2)})`);

  const hp = 100 + vitality;
  const ehp = Number(((hp * (100 + br)) / 100).toFixed(1));
  return {
    ehp,
    hp: Number(hp.toFixed(1)),
    bullet_resistance: Number(br.toFixed(1)),
    vitality: Number(vitality.toFixed(1)),
    speed_pct: Number(speed.toFixed(1)),
    stamina_regen: Number(stamina.toFixed(1)),
    healing_effectiveness: Number(healing.toFixed(1)),
    carry_weight: Number(carry.toFixed(1)),
    reaction_burn: 0,
    reaction_laceration: 0,
    container_slots: slots,
    container_effectiveness: Math.round(eff * 100),
    container_inner_protection: Math.round(innerProt * 100),
    contaminations,
    warnings,
    stat_breakdown: {
      ehp,
      bullet_resistance: Number(br.toFixed(1)),
      vitality: Number(vitality.toFixed(1)),
      speed_pct: Number(speed.toFixed(1)),
      healing_effectiveness: Number(healing.toFixed(1)),
    },
  };
}

export const MOCK_SAVED_BUILDS: SavedBuild[] = [
  {
    id: 'bld_tank_cent',
    name: 'Центурион · ПВП Жир (Берлога-6)',
    updated_at: '2026-12-17 13:15',
    input: {
      armor_id: '4ql1r',
      armor_upgrade: 15,
      container_id: 'g35n',
      artifacts: [
        { item_id: 'wg53', quality_pct: 128, upgrade: 15 },
        { item_id: 'y5w3', quality_pct: 132, upgrade: 15 },
        { item_id: 'y5w3', quality_pct: 124, upgrade: 15 },
        { item_id: '5rwq', quality_pct: 130, upgrade: 15 },
        { item_id: '5rwq', quality_pct: 125, upgrade: 15 },
        { item_id: 'qoq6', quality_pct: 122, upgrade: 15 },
      ],
    },
    summary_ehp: 618.4,
    summary_br: 472.6,
    summary_speed: -4.2,
  },
  {
    id: 'bld_speed_skif',
    name: 'Скиф-5 · Мобильность (Улей)',
    updated_at: '2026-12-16 20:40',
    input: {
      armor_id: 'm06k2',
      armor_upgrade: 15,
      container_id: 'p92d',
      artifacts: [
        { item_id: 'wg53', quality_pct: 120, upgrade: 15 },
        { item_id: 'kqgy', quality_pct: 135, upgrade: 15 },
        { item_id: 'kqgy', quality_pct: 130, upgrade: 15 },
        { item_id: '5rwq', quality_pct: 122, upgrade: 15 },
        { item_id: 'y5w3', quality_pct: 126, upgrade: 15 },
      ],
    },
    summary_ehp: 492.1,
    summary_br: 368.2,
    summary_speed: 18.4,
  },
];

export function mockCalcTtk(input: TtkInput): TtkResult {
  const w = MOCK_ITEMS.find((i) => i.id === input.weapon_id) ?? MOCK_ITEMS[0];
  const b = MOCK_ITEMS.find((i) => i.id === input.bullet_id);
  const upMult = 1 + input.weapon_upgrade * 0.016;
  const startDmg = (w.raw_stats.damage ?? 42) * upMult * (b?.raw_stats.damage_mult ?? 1);
  const endDmg = (w.raw_stats.end_damage ?? 30) * upMult * (b?.raw_stats.damage_mult ?? 1);
  const dStart = w.raw_stats.damage_dec_start ?? 16;
  const dEnd = w.raw_stats.damage_dec_end ?? 75;
  const rof = w.raw_stats.rof ?? 750;
  const clip = w.raw_stats.clip ?? 30;
  const reload = w.raw_stats.reload ?? 2.5;
  const headMult = w.raw_stats.head_mult ?? 1.4;
  const zoneMult = input.hit_zone === 'head' ? headMult : input.hit_zone === 'limbs' ? 0.7 : 1.0;
  const piercing = b?.raw_stats.piercing ?? 20;
  const effBr = Math.max(0, input.target_bullet_res * (1 - piercing / 100));
  const mitigation = 100 / (100 + effBr);
  const targetHp = Math.max(1, input.target_hp * (1 + input.target_vitality / 100));

  const points: TtkPoint[] = [];
  const step = 5;
  for (let d = 0; d <= input.max_distance; d += step) {
    const t = d <= dStart ? 0 : d >= dEnd ? 1 : (d - dStart) / Math.max(1, dEnd - dStart);
    const raw = startDmg + (endDmg - startDmg) * t;
    const dmg = Math.max(1, raw * zoneMult * mitigation);
    const btk = Math.ceil(targetHp / dmg);
    const reloads = Math.floor((btk - 1) / Math.max(1, clip));
    const ttkMs = ((btk - 1) * 60000) / rof + reloads * reload * 1000;
    const dps = (dmg * rof) / 60;
    points.push({
      distance: d,
      damage_per_shot: Number(dmg.toFixed(1)),
      btk,
      ttk_ms: Math.round(ttkMs),
      dps: Number(dps.toFixed(1)),
      needs_reload: reloads > 0,
    });
  }

  const pick = (dist: number) => points.find((p) => p.distance >= dist) ?? points[points.length - 1];
  return {
    weapon_name: w.name,
    bullet_name: b?.name ?? 'Стандартный патрон',
    rate_of_fire: rof,
    clip_size: clip,
    reload_time: reload,
    head_mult: headMult,
    points,
    point_10m: pick(10),
    point_35m: pick(35),
    point_75m: pick(75),
  };
}

export function mockCalcModules(weaponId: string, attachmentIds: string[]): ModuleCalcResult {
  const w = MOCK_ITEMS.find((i) => i.id === weaponId) ?? MOCK_ITEMS[0];
  const mods = attachmentIds.flatMap((id) => MOCK_ATTACHMENTS.find((a) => a.id === id) ?? []);
  const rows: Array<[key: string, label: string, unit: string, base: number]> = [
    ['recoil', 'Вертикальная отдача', '°', w.raw_stats.recoil ?? 0.45],
    ['h_recoil', 'Горизонтальная отдача', '°', w.raw_stats.h_recoil ?? 0.21],
    ['spread', 'Разброс', '°', w.raw_stats.spread ?? 0.28],
    ['hip_spread', 'Разброс от бедра', '°', w.raw_stats.hip_spread ?? 2.5],
    ['aim_switch', 'Прицеливание', 'с', w.raw_stats.aim_switch ?? 0.23],
    ['draw_time', 'Доставание', 'с', w.raw_stats.draw_time ?? 0.62],
    ['reload', 'Перезарядка', 'с', w.raw_stats.reload ?? 2.5],
    ['weight', 'Вес', 'кг', w.raw_stats.weight ?? 3.5],
  ];
  return {
    weapon_name: w.name,
    stats: rows.map(([key, label, unit, base]) => {
      const sum = mods.reduce((total, a) => total + (a.modifiers[key] ?? 0), 0);
      const modified = key === 'weight' ? base + sum : base * (1 + sum / 100);
      const delta = modified - base;
      return { key, label, unit, base, modified, delta, delta_pct: (delta / base) * 100, higher_is_better: false };
    }),
  };
}

export function mockCalcBarterTree(targetId: string, ownedIds: string[]): BarterTreeResult {
  const owned = new Set(ownedIds);
  const target = MOCK_BARTER_TARGETS.find((t) => t.item_id === targetId) ?? MOCK_BARTER_TARGETS[0];

  const isOwnedT2 = owned.has('7lrz3');
  const isOwnedT1 = owned.has('g4mdp');

  const root = {
    item_id: target.item_id,
    name: target.name,
    rank: target.rank,
    icon_url: target.icon_url,
    settlement: target.settlement,
    settlement_level: target.settlement_level,
    quantity: 1,
    owned: owned.has(target.item_id),
    money: 1200000,
    trade_coins: 0,
    children: [
      {
        item_id: '7lrz3',
        name: 'АК-103',
        rank: 'VETERAN',
        icon_url: icon('weapon/assault_rifle/7lrz3.png'),
        settlement: 'Бар «100 Рентген»',
        settlement_level: 7,
        quantity: 1,
        owned: isOwnedT2,
        money: 480000,
        trade_coins: 0,
        children: isOwnedT2
          ? []
          : [
              {
                item_id: 'g4mdp',
                name: 'АК-12',
                rank: 'VETERAN',
                icon_url: icon('weapon/assault_rifle/g4mdp.png'),
                settlement: 'Бар «100 Рентген»',
                settlement_level: 4,
                quantity: 1,
                owned: isOwnedT1,
                money: 160000,
                trade_coins: 0,
                children: [],
              },
            ],
      },
      {
        item_id: '9dk7l',
        name: 'Аномальная сыворотка',
        rank: 'MASTER',
        icon_url: icon('other/9dk7l.png'),
        quantity: 55,
        owned: owned.has('9dk7l'),
        money: 0,
        trade_coins: 0,
        children: [],
      },
      {
        item_id: '77ov6',
        name: 'Квантовая батарея',
        rank: 'MASTER',
        icon_url: icon('other/77ov6.png'),
        quantity: 45,
        owned: owned.has('77ov6'),
        money: 0,
        trade_coins: 0,
        children: [],
      },
    ],
  };

  const shopping: Array<{ item_id: string; name: string; rank: string; icon_url: string; quantity: number; category: string }> = [];
  if (!owned.has('9dk7l')) shopping.push({ item_id: '9dk7l', rank: 'MASTER', name: 'Аномальная сыворотка', icon_url: icon('other/9dk7l.png'), quantity: 55, category: 'Север' });
  if (!owned.has('77ov6')) shopping.push({ item_id: '77ov6', rank: 'MASTER', name: 'Квантовая батарея', icon_url: icon('other/77ov6.png'), quantity: 45, category: 'Север' });
  if (!isOwnedT2) {
    shopping.push({ item_id: 'vn0wr', rank: 'MASTER', name: 'Вещество 07270', icon_url: icon('other/vn0wr.png'), quantity: 140, category: 'Север' });
    shopping.push({ item_id: '6ol3p', rank: 'VETERAN', name: 'Северный мох', icon_url: icon('other/6ol3p.png'), quantity: 110, category: 'Север' });
    shopping.push({ item_id: '191ng', rank: 'MASTER', name: 'Фрагмент данных «Гамма»', icon_url: icon('other/191ng.png'), quantity: 75, category: 'Сигналы' });
  }
  if (!isOwnedT2 && !isOwnedT1) {
    shopping.push({ item_id: 'olzr6', rank: 'VETERAN', name: 'Фрагмент данных «Бета»', icon_url: icon('other/olzr6.png'), quantity: 50, category: 'Сигналы' });
    shopping.push({ item_id: 'olz36', rank: 'NEWBIE', name: 'Моток медной проволоки', icon_url: icon('other/olz36.png'), quantity: 90, category: 'Бар' });
  }

  const totalMoney = 1200000 + (isOwnedT2 ? 0 : 480000) + (isOwnedT2 || isOwnedT1 ? 0 : 160000);
  return {
    root,
    total_money: totalMoney,
    total_trade_coins: isOwnedT2 ? 1200 : 2850,
    shopping_list: shopping,
    settlements_required: [
      { name: target.settlement, level: target.settlement_level },
      { name: 'Бар «100 Рентген»', level: 7 },
    ],
  };
}

export function mockCalcUpgrade(
  fromLevel: number,
  toLevel: number,
  kind: 'gear' | 'artifact',
  toolPrice: number,
  partPrice: number,
): UpgradeCalcResult {
  const steps = [];
  let expTries = 0;
  let maxTries = 0;
  let expCost = 0;
  for (let lv = fromLevel + 1; lv <= toLevel; lv++) {
    const chance = Math.max(4, Math.round(92 * Math.pow(0.76, lv - 1)));
    const pity = lv <= 5 ? Math.ceil(100 / chance) : Math.min(48, Math.round(lv * 2.8));
    const expected = Math.min(pity, Number((100 / chance * 0.78).toFixed(1)));
    const stepTools = kind === 'gear' ? Math.max(1, Math.ceil(lv / 3)) : Math.max(1, Math.ceil(lv / 2));
    const stepParts = lv >= 5 ? Math.ceil((lv - 4) * 1.4) : 0;
    const tryCost = stepTools * toolPrice + stepParts * partPrice;
    const stepCost = Math.round(expected * tryCost);
    expTries += expected;
    maxTries += pity;
    expCost += stepCost;
    steps.push({
      level: lv,
      base_chance_pct: chance,
      pity_cap: pity,
      expected_tries: expected,
      expected_cost: stepCost,
    });
  }
  return {
    from_level: fromLevel,
    to_level: toLevel,
    kind,
    expected_attempts: Number(expTries.toFixed(1)),
    p90_attempts: Math.ceil(expTries * 1.42),
    guaranteed_max_attempts: maxTries,
    expected_tools: Math.round(expTries * 2.4),
    expected_parts: Math.round(expTries * 1.8),
    expected_cost: expCost,
    p90_cost: Math.round(expCost * 1.42),
    steps,
  };
}

export function mockCalcSensitivity(game: string, sens: number, dpi: number): SensitivityResult {
  const yawTable: Record<string, number> = {
    stalzone: 0.022,
    cs2: 0.022,
    valorant: 0.07,
    apex: 0.022,
    warzone: 0.0066,
    overwatch: 0.0066,
  };
  const srcYaw = yawTable[game] ?? 0.022;
  const cmPer360 = (360 / (Math.max(0.001, sens) * srcYaw * Math.max(100, dpi))) * 2.54;
  const conversions: Record<string, number> = {};
  for (const [k, yaw] of Object.entries(yawTable)) {
    conversions[k] = Number(((360 * 2.54) / (cmPer360 * yaw * dpi)).toFixed(4));
  }
  return {
    stalzone_sens: conversions.stalzone,
    cm_per_360: Number(cmPer360.toFixed(2)),
    in_per_360: Number((cmPer360 / 2.54).toFixed(2)),
    conversions,
  };
}

export function mockCalcEconomy(kind: 'battlepass' | 'arsenal' | 'donate', params: Record<string, number>): EconomyResult {
  if (kind === 'battlepass') {
    const cur = params.current_level ?? 120;
    const target = params.target_level ?? 500;
    const ptsPerLv = params.points_per_level ?? 1000;
    const dailyPts = Math.max(1, params.daily_points ?? 4500);
    const needPts = Math.max(0, (target - cur) * ptsPerLv);
    const days = Math.ceil(needPts / dailyPts);
    return {
      kind,
      headline_value: `${days} дн.`,
      headline_label: `До уровня ${target} (${needPts.toLocaleString('ru-RU')} очков)`,
      rows: [
        { label: 'Осталось уровней', value: `${Math.max(0, target - cur)}` },
        { label: 'Нужно очков', value: needPts.toLocaleString('ru-RU'), accent: 'gold' },
        { label: 'Очков в день', value: dailyPts.toLocaleString('ru-RU') },
        {
          label: 'Чтобы успеть, в день',
          value: Math.round(needPts / Math.max(1, params.days_left ?? 45)).toLocaleString('ru-RU'),
          accent: days <= (params.days_left ?? 45) ? 'ok' : 'danger',
        },
      ],
    };
  }
  if (kind === 'arsenal') {
    const repNeed = Math.max(0, (params.target_rep ?? 12000) - (params.current_rep ?? 2400));
    const rubPerRep = (params.item_price ?? 180000) / Math.max(1, params.rep_per_item ?? 250);
    const totalRub = Math.ceil(repNeed / Math.max(1, params.rep_per_item ?? 250)) * (params.item_price ?? 180000);
    return {
      kind,
      headline_value: `${(totalRub / 1_000_000).toFixed(2)} млн`,
      headline_label: `Оценка бюджета на ${repNeed.toLocaleString('ru-RU')} репутации Арсенала`,
      rows: [
        { label: 'Осталось репутации', value: repNeed.toLocaleString('ru-RU') },
        { label: 'Цена за 1 репутацию', value: `${rubPerRep.toLocaleString('ru-RU')} руб.` },
        { label: 'Итоговая стоимость', value: `${totalRub.toLocaleString('ru-RU')} руб.`, accent: 'gold' },
        { label: 'Эффективность', value: rubPerRep <= 900 ? 'Оптимально' : 'Дорого (ищите лоты дешевле)', accent: rubPerRep <= 900 ? 'ok' : 'danger' },
      ],
    };
  }
  const scCost = Math.max(1, params.stalcoins ?? 1000);
  const aucPrice = params.auction_price ?? 1450000;
  const taxPct = params.auction_tax_pct ?? 5;
  const net = Math.round(aucPrice * (1 - taxPct / 100));
  const rubPerSc = Math.round(net / scCost);
  return {
    kind,
    headline_value: `${rubPerSc.toLocaleString('ru-RU')} руб/SC`,
    headline_label: `Чистая выручка: ${net.toLocaleString('ru-RU')} руб. (налог ${taxPct}%)`,
    rows: [
      { label: 'Затраты в STALCOINS', value: `${scCost.toLocaleString('ru-RU')} SC` },
      { label: 'Цена на аукционе', value: `${aucPrice.toLocaleString('ru-RU')} руб.` },
      { label: 'Комиссия аукциона', value: `-${(aucPrice - net).toLocaleString('ru-RU')} руб.`, accent: 'danger' },
      { label: 'Курс обмена', value: `${rubPerSc.toLocaleString('ru-RU')} руб. за 1 SC`, accent: rubPerSc >= 1200 ? 'ok' : 'gold' },
    ],
  };
}

export const MOCK_TIER_LISTS: TierList[] = [
  {
    id: 'tl_master_ar',
    name: 'Мета-оружие Севера (Мастер)',
    updated_at: '2026-12-17 12:00',
    tiers: {
      S: MOCK_ITEMS.filter((i) => ['6wr5j', 'wjo4p'].includes(i.id)),
      A: MOCK_ITEMS.filter((i) => ['knl30', 'zz2ky'].includes(i.id)),
      B: [],
      C: [],
      D: [],
    },
  },
];

export const MOCK_MAP_STATE: MapState = {
  visible: false,
  loaded: false,
  click_through: false,
  preset: 'pda_center',
  opacity: 0.9,
  url: 'https://stalzone.wiki/maps',
  compact_css: true,
  exclude_capture: true,
  auto_unload_minutes: 5,
  idle_seconds: 0,
};

export const MOCK_DIAGNOSTICS: DiagnosticsResult = {
  checks: [
    { id: 'window', label: 'Игра', status: 'ok', detail: 'STALZONE, 1920×1080' },
    { id: 'dpi', label: 'Масштаб экрана', status: 'ok', detail: '100%' },
    { id: 'wda', label: 'Подсказки не видны на стриме', status: 'ok', detail: 'OBS и скриншоты их не захватят' },
    { id: 'hotkeys', label: 'Горячие клавиши', status: 'ok', detail: 'Все работают' },
    { id: 'exbo_db', label: 'База предметов', status: 'ok', detail: 'Предметов: 2 415' },
  ],
  game_window_found: true,
  game_window_title: 'STALZONE',
  dpi_scale: 1.0,
  wda_supported: true,
  hotkey_conflicts: [],
  app_ram_mb: 18.4,
};

export const MOCK_MEMORY: MemoryStats = {
  process_rss_mb: 18.4,
  map_engine_loaded: false,
  db_loaded_ms: 9.4,
  capture_sleeping: false,
};

const entry = (id: string, label: string, count: number, groups: CategoryEntry[] = []): CategoryEntry => ({
  id,
  label,
  count,
  groups,
});

export const MOCK_CATEGORIES: CategoryEntry[] = [
  entry('@weapon', 'Оружие', 358, [
    entry('@weapon/assault_rifle', 'Автоматы', 141),
    entry('@weapon/sniper_rifle', 'Снайперские винтовки', 63),
  ]),
  entry('@gear', 'Броня', 212, [entry('@gear/combat', 'Боевая', 48), entry('@gear/combined', 'Комбинированная', 41)]),
  entry('@artefact', 'Артефакты', 103, [
    entry('@artefact/electrophysical', 'Электрофизические', 27),
    entry('@artefact/biochemical', 'Биохимические', 24),
  ]),
  entry('@storage', 'Контейнеры и рюкзаки', 96, [entry('@storage/container', 'Контейнеры', 42)]),
];

/** Numbers here only look believable; the real ones come from the game tables in Rust. */
export function mockItemDetail(id: string, level: number, quality: number): ItemDetail | null {
  const item = MOCK_ITEMS.find((i) => i.id === id);
  if (!item) return null;
  const isArtefact = item.category.startsWith('artefact');
  const upgradable = /^(weapon|armor|artefact)/.test(item.category);
  const growth = (isArtefact ? quality / 100 : 1) * (1 + level * (isArtefact ? 0.02 : 0.015));
  const ref = (i: number, amount: number): ItemRef => {
    const other = MOCK_ITEMS[i];
    return { item_id: other.id, name: other.name, rank: other.rank, icon_url: other.icon_url, amount };
  };
  return {
    ...toItemSummary(item),
    description: item.description,
    stats: item.stats.map((s) => {
      const grows = growth !== 1 && s.numeric !== undefined && /damage|bullet_res|vitality|speed|stamina|healing/.test(s.key);
      const numeric = grows ? Math.round((s.numeric ?? 0) * growth * 100) / 100 : s.numeric;
      return {
        key: s.key,
        label: s.label,
        value: grows ? s.value.replace(/-?\d+([.,]\d+)?/, String(numeric)) : s.value,
        numeric,
        tone: s.group === 'Свойства' ? 'good' : s.group === 'Заражения' ? 'bad' : 'neutral',
        changed: grows,
      };
    }),
    upgradable,
    has_quality: isArtefact,
    tradable: !item.category.startsWith('containers'),
    from_anomaly: isArtefact,
    barter: isArtefact
      ? []
      : [
          {
            places: ['Бар', 'Росток'],
            level: 4,
            offers: [
              { money: 250000, trade_coins: 0, items: [ref(0, 1), ref(8, 12), ref(9, 40)] },
              { money: 0, trade_coins: 35, items: [ref(1, 1)] },
            ],
          },
        ],
    crafts: item.category.startsWith('containers')
      ? [{ bench: 'Верстак', amount: 1, skills: ['Инженер 3'], energy: 120, items: [ref(2, 2), ref(3, 6)] }]
      : [],
    used_in_barter: [ref(1, 1), ref(2, 1)],
    used_in_crafts: [],
  };
}

export function toItemSummary(item: ItemSummary): ItemSummary {
  return {
    id: item.id,
    name: item.name,
    category: item.category,
    category_label: item.category_label,
    rank: item.rank,
    icon_url: item.icon_url,
    weight: item.weight,
    primary_metric: item.primary_metric,
  };
}
