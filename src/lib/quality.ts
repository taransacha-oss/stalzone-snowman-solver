import { t } from './i18n';
/** Lowest and highest artifact quality the game can roll, in percent. */
export const MIN_QUALITY = 85;
export const MAX_QUALITY = 190;

/** Artifacts have no rank of their own: the game names and colours them by quality. */
export const QUALITIES = [
  { rank: 'DEFAULT', label: t('Обычный'), from: MIN_QUALITY, to: 100 },
  { rank: 'NEWBIE', label: t('Необычный'), from: 101, to: 114 },
  { rank: 'STALKER', label: t('Особый'), from: 115, to: 129 },
  { rank: 'VETERAN', label: t('Редкий'), from: 130, to: 144 },
  { rank: 'MASTER', label: t('Исключительный'), from: 145, to: 159 },
  { rank: 'LEGEND', label: t('Легендарный'), from: 160, to: 174 },
  { rank: 'UNIQUE', label: t('Уникальный'), from: 175, to: MAX_QUALITY },
];

export function artifactQuality(pct: number) {
  if (pct <= 100) return QUALITIES[0];
  return [...QUALITIES.slice(2)].reverse().find((q) => pct >= q.from) ?? QUALITIES[1];
}
