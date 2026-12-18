import {
  ArrowLeftRight,
  Backpack,
  Calculator,
  Globe,
  Settings,
  Shield,
  Snowflake,
  type LucideIcon,
} from 'lucide-react';
import type { RouteId } from '../types/ipc';
import { t } from './i18n';

export interface NavItem {
  id: RouteId;
  label: string;
  /** Words the search finds this screen by. */
  keywords: string;
}

export interface NavSection {
  id: string;
  label: string;
  icon: LucideIcon;
  routes: NavItem[];
}

export const NAV_SECTIONS: NavSection[] = [
  {
    id: 'snowman',
    label: t('Снеговик'),
    icon: Snowflake,
    routes: [
      { id: 'snowman', label: t('Поле'), keywords: t('снеговик турбовик лотерея оверлей солвер подсказка') },
      { id: 'stats', label: t('Статистика'), keywords: t('реплей уголь история дроп награды csv') },
      { id: 'patterns', label: t('Закономерности'), keywords: t('паттерны тепловая карта частота') },
    ],
  },
  {
    id: 'items',
    label: t('Предметы'),
    icon: Backpack,
    routes: [
      { id: 'items', label: t('Каталог'), keywords: t('предметы база сравнение exbo') },
      { id: 'tier_list', label: t('Тир-листы'), keywords: t('рейтинг png тир') },
    ],
  },
  {
    id: 'gear',
    label: t('Сборки'),
    icon: Shield,
    routes: [
      { id: 'builds', label: t('Сборка'), keywords: t('артефакты контейнер броня ehp пулестойкость') },
      { id: 'modules', label: t('Обвесы'), keywords: t('модули глушитель рукоятка прицел') },
      { id: 'ttk', label: t('Урон и TTK'), keywords: t('ттк бтк дистанция оружие патроны') },
    ],
  },
  {
    id: 'craft',
    label: t('Бартер'),
    icon: ArrowLeftRight,
    routes: [
      { id: 'barter', label: t('Бартер'), keywords: t('убежище ресурсы крафт рецепты') },
      { id: 'upgrades', label: t('Заточка'), keywords: t('инструменты запаски гарант улучшение') },
    ],
  },
  {
    id: 'tools',
    label: t('Расчёты'),
    icon: Calculator,
    routes: [
      { id: 'economy', label: t('Пропуск и валюта'), keywords: t('бп арсенал донат сталкойны аукцион') },
      { id: 'sensitivity', label: t('Сенса'), keywords: t('мышь dpi чувствительность cs2 valorant') },
      { id: 'pda_format', label: t('Текст КПК'), keywords: t('цвет сообщение формат') },
    ],
  },
  {
    id: 'online',
    label: t('Онлайн'),
    icon: Globe,
    routes: [{ id: 'online_hub', label: t('Онлайн'), keywords: t('промокоды гайды аукцион игроки wiki') }],
  },
];

export const SETTINGS_SECTION: NavSection = {
  id: 'system',
  label: t('Настройки'),
  icon: Settings,
  routes: [
    { id: 'settings', label: t('Настройки'), keywords: t('хоткеи клавиши тема снег трей обновления токен язык сервер карта') },
    { id: 'diagnostics', label: t('Диагностика'), keywords: t('логи баг память ошибка отчёт') },
  ],
};

export const ALL_SECTIONS = [...NAV_SECTIONS, SETTINGS_SECTION];

export const ROUTE_SECTION = Object.fromEntries(
  ALL_SECTIONS.flatMap((s) => s.routes.map((r) => [r.id, s])),
) as Record<RouteId, NavSection>;
