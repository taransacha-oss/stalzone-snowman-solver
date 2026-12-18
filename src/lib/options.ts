import type { ItemNames, Language, MapPreset, Server, SnowfallIntensity, ThemeMode } from '../types/ipc';
import { t } from './i18n';

type Options<T> = ReadonlyArray<{ id: T; label: string; title?: string }>;

/** Every language is named in itself, so it can be found from any other one. */
export const LANGUAGES: Options<Language> = [
  { id: 'ru', label: 'Русский' },
  { id: 'en', label: 'English' },
  { id: 'uk', label: 'Українська' },
];

export const SERVERS: Options<Server> = [
  { id: 'ru', label: 'RU' },
  { id: 'eu', label: 'EU', title: t('EU, NA и SEA') },
];

export const ITEM_NAMES: Options<ItemNames> = [
  { id: 'auto', label: t('Как в игре') },
  { id: 'ru', label: t('Русские') },
  { id: 'en', label: t('Английские') },
];

export const THEMES: Options<ThemeMode> = [
  { id: 'winter', label: t('Новогодняя') },
  { id: 'dark', label: t('Графит') },
];

export const SNOW: Options<SnowfallIntensity | 'off'> = [
  { id: 'off', label: t('Нет') },
  { id: 'light', label: t('Лёгкий') },
  { id: 'medium', label: t('Средний') },
  { id: 'blizzard', label: t('Метель') },
];

export const MAP_PRESETS: Options<MapPreset> = [
  { id: 'pda_center', label: t('По центру') },
  { id: 'mini_tl', label: t('Слева сверху') },
  { id: 'mini_tr', label: t('Справа сверху') },
];
