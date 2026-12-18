import {
  Activity,
  Award,
  BarChart3,
  Coins,
  Compass,
  Cpu,
  Crosshair,
  Database,
  FileText,
  FlaskConical,
  GitBranch,
  Globe,
  Grid3X3,
  Hammer,
  ListOrdered,
  MousePointerClick,
  Settings,
  Shield,
  Sliders,
  Snowflake,
  Wrench,
  type LucideIcon,
} from 'lucide-react';
import type { RouteId } from '../types/ipc';

export interface NavItem {
  id: RouteId;
  group: 'snowman' | 'wiki' | 'zone' | 'system';
  label: string;
  shortTitle: string;
  subtitle: string;
  icon: LucideIcon;
  badge?: string;
  keywords: string[];
}

export const NAV_GROUPS: Array<{ id: NavItem['group']; label: string }> = [
  { id: 'snowman', label: 'Снеговик' },
  { id: 'wiki', label: 'База и калькуляторы' },
  { id: 'zone', label: 'Зона и онлайн' },
  { id: 'system', label: 'Система' },
];

export const NAV_ITEMS: NavItem[] = [
  {
    id: 'snowman',
    group: 'snowman',
    label: 'Оверлей и CV',
    shortTitle: 'Оверлей и солвер 5x6',
    subtitle: 'Байесовский солвер Снеговика / Турбовика и статус CV-захвата',
    icon: Snowflake,
    badge: 'F8',
    keywords: ['снеговик', 'турбовик', 'лотерея', 'оверлей', 'солвер', 'snowman', 'cv'],
  },
  {
    id: 'stats',
    group: 'snowman',
    label: 'Статистика и реплеи',
    shortTitle: 'Статистика и реплеи',
    subtitle: 'KPI сессий, экономия угля, индекс удачи и пошаговый разбор досок',
    icon: BarChart3,
    keywords: ['статистика', 'реплей', 'уголь', 'история', 'stats', 'csv'],
  },
  {
    id: 'patterns',
    group: 'snowman',
    label: 'Закономерности',
    shortTitle: 'Лаборатория закономерностей',
    subtitle: 'Тепловая карта 5x6, z-оценки, хи-квадрат и кросс-валидация приора',
    icon: Grid3X3,
    keywords: ['паттерны', 'закономерности', 'хи-квадрат', 'приор', 'heatmap'],
  },
  {
    id: 'simulator',
    group: 'snowman',
    label: 'Симулятор',
    shortTitle: 'Симулятор и Rust-бенчмарк',
    subtitle: 'Сравнение стратегий Солвер / Ромб / Случайный на 100–2000 играх',
    icon: Cpu,
    keywords: ['симулятор', 'бенчмарк', 'rust', 'benchmark', 'тест'],
  },
  {
    id: 'items',
    group: 'wiki',
    label: 'Предметы и сравнение',
    shortTitle: 'Каталог EXBO и сравнение',
    subtitle: 'Мгновенный поиск по 2 415 предметам официальной базы EXBO и сравнение 2–4 позиций',
    icon: Database,
    keywords: ['предметы', 'каталог', 'сравнение', 'база', 'exbo', 'items'],
  },
  {
    id: 'builds',
    group: 'wiki',
    label: 'Сборки артефактов',
    shortTitle: 'Калькулятор сборок артефактов',
    subtitle: 'Броня + Контейнер + Артефакты, EHP, баланс 5 заражений и сравнение сборок',
    icon: Shield,
    keywords: ['сборки', 'артефакты', 'контейнер', 'ehp', 'пулестойкость', 'builds'],
  },
  {
    id: 'ttk',
    group: 'wiki',
    label: 'Калькулятор ТТК',
    shortTitle: 'Калькулятор TTK / BTK',
    subtitle: 'Сравнение до 3 сборок оружия и патронов по дистанции 0–150 м',
    icon: Crosshair,
    keywords: ['ттк', 'бтк', 'урон', 'дистанция', 'оружие', 'ttk', 'btk'],
  },
  {
    id: 'modules',
    group: 'wiki',
    label: 'Модули оружия',
    shortTitle: 'Калькулятор модулей оружия',
    subtitle: 'Совместимые обвесы EXBO по слотам и точные дельты отдачи, разброса и веса',
    icon: Wrench,
    keywords: ['модули', 'обвесы', 'глушитель', 'рукоятка', 'прицел', 'modules'],
  },
  {
    id: 'barter',
    group: 'wiki',
    label: 'Бартер и Убежище',
    shortTitle: 'Дерево бартера и Убежище',
    subtitle: 'Полный расчёт цепочки бартера по 14 базам с исключением имеющихся предметов',
    icon: GitBranch,
    keywords: ['бартер', 'убежище', 'ресурсы', 'крафт', 'barter', 'hideout'],
  },
  {
    id: 'upgrades',
    group: 'wiki',
    label: 'Заточка',
    shortTitle: 'Калькулятор заточки +0..+15',
    subtitle: 'Матожидание и p90 затрат инструментов, запасок и гаранта заточки',
    icon: Hammer,
    keywords: ['заточка', 'инструменты', 'запаски', 'гарант', 'upgrade'],
  },
  {
    id: 'sensitivity',
    group: 'wiki',
    label: 'Конвертер сенсы',
    shortTitle: 'Конвертер чувствительности',
    subtitle: 'Двусторонний пересчёт STALZONE <-> CS2 / Valorant / Apex / Warzone / OW + cm/360°',
    icon: MousePointerClick,
    keywords: ['сенса', 'мышь', 'dpi', 'cm/360', 'sensitivity'],
  },
  {
    id: 'pda_format',
    group: 'wiki',
    label: 'Текст КПК',
    shortTitle: 'Редактор текста КПК',
    subtitle: 'Цветовые теги STALZONE КПК, палитра и предпросмотр сообщения',
    icon: FileText,
    keywords: ['кпк', 'текст', 'цвет', 'формат', 'pda'],
  },
  {
    id: 'economy',
    group: 'wiki',
    label: 'БП / Арсенал / Донат',
    shortTitle: 'БП, Арсенал и Донат-калькулятор',
    subtitle: 'Расчёт уровней боевого пропуска, репутации Арсенала и курса STALCOINS',
    icon: Coins,
    keywords: ['бп', 'арсенал', 'донат', 'сталкойны', 'аукцион', 'economy'],
  },
  {
    id: 'tier_list',
    group: 'wiki',
    label: 'Тир-листы',
    shortTitle: 'Конструктор тир-листов S/A/B/C/D',
    subtitle: 'Локальные тир-листы из реальных предметов EXBO с экспортом в PNG',
    icon: ListOrdered,
    keywords: ['тир-лист', 'рейтинг', 'png', 'tier'],
  },
  {
    id: 'map',
    group: 'zone',
    label: 'Карта Зоны',
    shortTitle: 'Контроллер Карты Зоны',
    subtitle: 'Отдельный ленивый оверлей stalzone.wiki/maps, сквозной режим и выгрузка RAM',
    icon: Compass,
    badge: 'Alt+M',
    keywords: ['карта', 'зона', 'оверлей', 'map', 'stalzone.wiki'],
  },
  {
    id: 'online_hub',
    group: 'zone',
    label: 'Онлайн-хаб',
    shortTitle: 'Онлайн-хаб stalzone.wiki и EXBO API',
    subtitle: 'Промокоды, гайды, публичные сборки и официальный EXBO Public API (Аукцион/Игроки)',
    icon: Globe,
    keywords: ['промокоды', 'гайды', 'онлайн', 'аукцион', 'игроки', 'wiki', 'api'],
  },
  {
    id: 'settings',
    group: 'system',
    label: 'Настройки и хоткеи',
    shortTitle: 'Настройки, хоткеи и база EXBO',
    subtitle: 'Темы PDA, снегопад, ультра-лёгкий трей, хоткеи, синхронизация EXBO и обновления',
    icon: Settings,
    keywords: ['настройки', 'хоткеи', 'тема', 'трей', 'обновления', 'settings'],
  },
  {
    id: 'diagnostics',
    group: 'system',
    label: 'Логи и Баг-репорт',
    shortTitle: 'Диагностика, память и баг-репорт',
    subtitle: 'Пассивные проверки Win32/WDA, потребление RAM и генерация безопасного архива логов',
    icon: Activity,
    keywords: ['логи', 'диагностика', 'баг', 'память', 'ram', 'diagnostics'],
  },
];

export const ROUTE_MAP: Record<RouteId, NavItem> = Object.fromEntries(
  NAV_ITEMS.map((item) => [item.id, item]),
) as Record<RouteId, NavItem>;

export { Award, FlaskConical, Sliders };
