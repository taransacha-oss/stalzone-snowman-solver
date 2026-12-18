import type { Language } from '../types/ipc';

/** Russian texts are the keys; the other languages are looked up in their dictionaries. */
type Dictionary = Record<string, string>;

const DICTIONARIES: Record<Exclude<Language, 'ru'>, () => Promise<{ default: Dictionary }>> = {
  en: () => import('../i18n/en.json'),
  uk: () => import('../i18n/uk.json'),
};

const LOCALES: Record<Language, string> = { ru: 'ru-RU', en: 'en-US', uk: 'uk-UA' };

let lang: Language = 'ru';
let dictionary: Dictionary = {};

/** Has to finish before any screen is imported: many labels are module constants. */
export async function loadLanguage(next: Language) {
  lang = next in LOCALES ? next : 'ru';
  dictionary = lang === 'ru' ? {} : (await DICTIONARIES[lang]()).default;
  document.documentElement.lang = lang;
}

export const currentLanguage = () => lang;
export const currentLocale = () => LOCALES[lang];

function lookUp(key: string): string {
  const found = dictionary[key];
  if (found === undefined && lang !== 'ru' && import.meta.env.DEV) console.warn(`[i18n] ${lang}: ${key}`);
  return found ?? key;
}

/** t('Найдено {0} из {1}', 3, 4) */
export function t(text: string, ...args: Array<string | number>): string {
  const out = lookUp(text);
  return args.length === 0 ? out : out.replace(/\{(\d)\}/g, (_, i) => String(args[Number(i)] ?? ''));
}

export const fmt = (n: number, digits = 0) =>
  n.toLocaleString(currentLocale(), { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const signed = (n: number, digits = 1) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${fmt(Math.abs(n), digits)}`;

/** The form of a word that goes with the number: pluralWord(5, 'ход', 'хода', 'ходов') gives "ходов". */
export function pluralWord(n: number, one: string, few: string, many: string) {
  const forms = lookUp(`${one}|${few}|${many}`).split('|');
  const abs = Math.abs(Math.round(n));
  if (forms.length === 2) return abs === 1 ? forms[0] : forms[1];
  const d = abs % 100;
  const last = d % 10;
  return d > 10 && d < 20 ? forms[2] : last === 1 ? forms[0] : last >= 2 && last <= 4 ? forms[1] : forms[2];
}

/** plural(5, 'ход', 'хода', 'ходов') gives "5 ходов", "5 moves" or "5 ходів". */
export const plural = (n: number, one: string, few: string, many: string) =>
  `${fmt(n)} ${pluralWord(n, one, few, many)}`;
