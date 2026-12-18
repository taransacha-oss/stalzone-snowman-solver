import { useEffect, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react';
import { ArrowDownToLine, MonitorUp, RefreshCw, Sliders } from 'lucide-react';
import { ScreenReadingChoice } from '../components/ScreenReading';
import { attempt, fmt, Slider, Switch, Tabs, toast } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import { ITEM_NAMES, LANGUAGES, MAP_PRESETS, SERVERS, SNOW, THEMES } from '../lib/options';
import type { AppConfig, AppInfo, DbMeta, SnowfallIntensity, UpdateInfo } from '../types/ipc';

interface SettingsPageProps {
  config: AppConfig;
  onUpdateConfig: (next: AppConfig) => Promise<void>;
  onOpenOnboarding: () => void;
  onUpdateFound: (info: UpdateInfo) => void;
}

const HOTKEYS: Array<[action: string, label: string]> = [
  ['toggle_panel', t('Показать или скрыть это окно')],
  ['toggle_overlay', t('Пауза подсказок')],
  ['reset_card', t('Новая карта снеговика')],
  ['toggle_minimal', t('Только лучший ход')],
  ['calibrate', t('Указать поле рамкой')],
  ['toggle_map', t('Карта поверх игры')],
  ['toggle_map_clickthrough', t('Клики сквозь карту')],
];
const NAMED_KEYS = new Set(['Insert', 'Delete', 'Home', 'End', 'PageUp', 'PageDown', 'Space', 'Pause']);

/** Name of the pressed key as the backend understands it. `code` does not depend on the layout. */
function keyName(code: string): string | null {
  if (/^(F\d{1,2}|Numpad\d)$/.test(code) || NAMED_KEYS.has(code)) return code;
  if (/^Key[A-Z]$/.test(code)) return code.slice(3);
  if (/^Digit\d$/.test(code)) return code.slice(5);
  return null;
}

function HotkeyField({ value, label, onChange }: { value: string; label: string; onChange: (next: string) => void }) {
  const [listening, setListening] = useState(false);

  const onKeyDown = (e: ReactKeyboardEvent) => {
    if (!listening) return;
    e.preventDefault();
    e.stopPropagation();
    if (e.key === 'Escape') {
      setListening(false);
      return;
    }
    const key = keyName(e.code);
    if (!key) return;
    if (!e.ctrlKey && !e.altKey && /^([A-Z0-9]|Space)$/.test(key)) {
      toast(t('Добавь Ctrl или Alt, иначе клавиша перестанет работать в игре'), 'info');
      return;
    }
    setListening(false);
    onChange([e.ctrlKey && 'Ctrl', e.altKey && 'Alt', e.shiftKey && 'Shift', key].filter(Boolean).join('+'));
  };

  return (
    <button
      className={`pda-btn ${listening ? 'accent' : ''}`}
      style={{ minWidth: 132 }}
      aria-label={`${label}: ${value}`}
      onClick={() => setListening(true)}
      onBlur={() => setListening(false)}
      onKeyDown={onKeyDown}
    >
      {listening ? t('Нажми клавиши') : value}
    </button>
  );
}

export function SettingsPage({ config, onUpdateConfig, onOpenOnboarding, onUpdateFound }: SettingsPageProps) {
  const [info, setInfo] = useState<AppInfo | null>(null);
  const [meta, setMeta] = useState<DbMeta | null>(null);
  const [busy, setBusy] = useState<'db' | 'update' | null>(null);
  const [token, setToken] = useState(config.exbo_api_token);

  useEffect(() => {
    api.getAppInfo().then(setInfo);
  }, []);
  useEffect(() => {
    api.dbGetMeta().then(setMeta, () => undefined);
  }, [config.server]);
  useEffect(() => setToken(config.exbo_api_token), [config.exbo_api_token]);

  const set = (patch: Partial<AppConfig>) => onUpdateConfig({ ...config, ...patch });

  const setHotkey = (action: string, next: string) => {
    const taken = HOTKEYS.find(([a]) => a !== action && config.hotkeys[a]?.toUpperCase() === next.toUpperCase());
    if (taken) toast(t('{0} уже занята: {1}', next, taken[1].toLowerCase()), 'danger');
    else set({ hotkeys: { ...config.hotkeys, [action]: next } });
  };

  const checkUpdates = async () => {
    setBusy('update');
    const found = await attempt(() => api.checkUpdates());
    setBusy(null);
    if (found) onUpdateFound(found);
    else if (found === null) toast(t('Стоит последняя версия'));
  };

  const syncDb = async () => {
    setBusy('db');
    const next = await attempt(() => api.dbSyncFromGithub());
    setBusy(null);
    if (!next) return;
    setMeta(next);
    toast(t('База обновлена: {0} предметов', fmt(next.items_count)));
  };

  return (
    <div className="grid-2" style={{ alignItems: 'start' }}>
      <div className="stack">
        <div className="pda-panel stack" style={{ gap: 18 }}>
          <span className="pda-panel-title">{t('Игра и язык')}</span>
          <div>
            <span className="pda-label">{t('Сервер')}</span>
            <Tabs value={config.server} options={SERVERS} onChange={(server) => set({ server })} />
          </div>
          <div>
            <span className="pda-label">{t('Язык программы')}</span>
            <Tabs value={config.language} options={LANGUAGES} onChange={(language) => set({ language })} />
          </div>
          <div>
            <span className="pda-label">{t('Названия предметов')}</span>
            <Tabs value={config.item_names} options={ITEM_NAMES} onChange={(item_names) => set({ item_names })} />
            {config.language === 'uk' && (
              <div className="small dim" style={{ marginTop: 8 }}>
                {t('Украинских названий в самой игре нет, поэтому предметы подписаны так, как их видно в клиенте.')}
              </div>
            )}
          </div>
        </div>

        <div className="pda-panel stack" style={{ gap: 18 }}>
          <span className="pda-panel-title">{t('Вид')}</span>
          <div>
            <span className="pda-label">{t('Тема')}</span>
            <Tabs value={config.theme} options={THEMES} onChange={(theme) => set({ theme })} />
          </div>
          <div>
            <span className="pda-label">{t('Снег')}</span>
            <Tabs<SnowfallIntensity | 'off'>
              value={config.snowfall_enabled ? config.snowfall_intensity : 'off'}
              options={SNOW}
              onChange={(v) => set(v === 'off' ? { snowfall_enabled: false } : { snowfall_enabled: true, snowfall_intensity: v })}
            />
          </div>
        </div>

        <div className="pda-panel stack" style={{ gap: 18 }}>
          <span className="pda-panel-title">{t('Снеговик')}</span>
          <ScreenReadingChoice
            manual={config.safe_manual_mode}
            onChange={(manual) => attempt(() => api.snowmanSetSafeMode(manual)).then(() => set({ safe_manual_mode: manual }))}
          />
          {!config.safe_manual_mode && (
            <>
              <Slider
                label={t('Непрозрачность подсказок')}
                min={35}
                max={100}
                value={Math.round(config.overlay_opacity * 100)}
                format={(v) => `${v}%`}
                onChange={(v) => set({ overlay_opacity: v / 100 })}
              />
              <Switch
                checked={config.show_runner_up && !config.minimal_mode}
                label={t('Показывать второй и третий ход')}
                onChange={(v) => set(v ? { show_runner_up: true, minimal_mode: false } : { show_runner_up: false })}
              />
              <Switch
                checked={config.show_zero_markers && !config.minimal_mode}
                label={t('Зачёркивать пустые ячейки')}
                onChange={(v) => set(v ? { show_zero_markers: true, minimal_mode: false } : { show_zero_markers: false })}
              />
            </>
          )}
        </div>

        <div className="pda-panel stack" style={{ gap: 18 }}>
          <div className="pda-panel-header">
            <span className="pda-panel-title">{t('Карта поверх игры')}</span>
            <button className="pda-btn sm" onClick={() => attempt(() => api.mapToggle())}>
              <MonitorUp size={15} />
              {t('Открыть')}
              <span className="pda-kbd">{config.hotkeys.toggle_map}</span>
            </button>
          </div>
          <div className="small dim">{t('Отдельное окно с картой сайта stalzone.wiki.')}</div>
          <div>
            <span className="pda-label">{t('Где показывать')}</span>
            <Tabs value={config.map_preset} options={MAP_PRESETS} onChange={(map_preset) => set({ map_preset })} />
          </div>
          <Slider
            label={t('Непрозрачность')}
            min={30}
            max={100}
            value={Math.round(config.map_opacity * 100)}
            format={(v) => `${v}%`}
            onChange={(v) => set({ map_opacity: v / 100 })}
          />
          <Switch
            checked={config.map_click_through}
            label={t('Клики проходят в игру')}
            hint={config.hotkeys.toggle_map_clickthrough}
            onChange={(v) => set({ map_click_through: v })}
          />
        </div>

        <div className="pda-panel stack" style={{ gap: 18 }}>
          <span className="pda-panel-title">{t('Работа')}</span>
          <Switch
            checked={config.ultra_light_tray}
            label={t('Экономить память в трее')}
            hint={t('Окно откроется чуть медленнее')}
            onChange={(v) => set({ ultra_light_tray: v })}
          />
          <Switch
            checked={config.sleep_when_game_closed}
            label={t('Спать, пока игра закрыта')}
            onChange={(v) => set({ sleep_when_game_closed: v })}
          />
          <Switch
            checked={config.check_updates_on_startup}
            label={t('Искать обновления при запуске')}
            onChange={(v) => set({ check_updates_on_startup: v })}
          />
        </div>
      </div>

      <div className="stack">
        <div className="pda-panel stack" style={{ gap: 10 }}>
          <span className="pda-panel-title">{t('Клавиши')}</span>
          {HOTKEYS.map(([action, label]) => (
            <div key={action} className="row-between" style={{ flexWrap: 'nowrap' }}>
              <span>{label}</span>
              <HotkeyField label={label} value={config.hotkeys[action] ?? ''} onChange={(v) => setHotkey(action, v)} />
            </div>
          ))}
        </div>

        <div className="pda-panel stack" style={{ gap: 14 }}>
          <span className="pda-panel-title">{t('Обновления')}</span>
          <div className="row-between" style={{ flexWrap: 'nowrap' }}>
            <span>
              {t('Программа')}
              <span className="small dim" style={{ display: 'block' }}>
                {t('Версия')} {info?.version ?? '…'}
              </span>
            </span>
            <button className="pda-btn" disabled={busy === 'update'} onClick={checkUpdates}>
              <ArrowDownToLine size={16} />
              {busy === 'update' ? t('Ищу…') : t('Проверить')}
            </button>
          </div>
          <div className="row-between" style={{ flexWrap: 'nowrap' }}>
            <span>
              {t('База предметов')}
              {meta && (
                <span className="small dim" style={{ display: 'block' }}>
                  {busy === 'db'
                    ? t('Скачиваю около 150 МБ, это займёт пару минут')
                    : t('{0} предметов, {1}', fmt(meta.items_count), meta.synced_at)}
                </span>
              )}
            </span>
            <button className="pda-btn" disabled={busy === 'db'} onClick={syncDb}>
              <RefreshCw size={16} />
              {busy === 'db' ? t('Обновляю…') : t('Обновить')}
            </button>
          </div>
        </div>

        <div className="pda-panel stack" style={{ gap: 8 }}>
          <span className="pda-panel-title">{t('Токен EXBO API')}</span>
          <input
            type="password"
            className="pda-input mono"
            autoComplete="off"
            aria-label={t('Токен EXBO API')}
            placeholder={t('Нужен только для аукциона и игроков')}
            value={token}
            onChange={(e) => setToken(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
            onBlur={() => {
              if (token.trim() !== config.exbo_api_token) set({ exbo_api_token: token.trim() });
            }}
          />
          <span className="small dim">{t('Хранится только на этом компьютере.')}</span>
        </div>

        <div className="small dim">
          {t('Skhron делают игроки. Это не продукт EXBO, и компания за него не отвечает. Названия и картинки предметов взяты из открытой базы игры.')}
        </div>

        <button className="pda-btn ghost" style={{ alignSelf: 'flex-start' }} onClick={onOpenOnboarding}>
          <Sliders size={16} />
          {t('Пройти первую настройку заново')}
        </button>
      </div>
    </div>
  );
}
