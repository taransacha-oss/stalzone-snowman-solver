import { useEffect, useState } from 'react';
import {
  ArrowDownToLine,
  Bug,
  Database,
  Keyboard,
  RefreshCw,
  Save,
  Sliders,
} from 'lucide-react';
import { api } from '../lib/ipc';
import type { AppConfig, DbMeta, RouteId, SnowfallIntensity, ThemeMode, UpdateInfo } from '../types/ipc';

interface SettingsPageProps {
  config: AppConfig;
  onUpdateConfig: (next: AppConfig) => Promise<void>;
  onOpenOnboarding: () => void;
  onUpdateFound: (info: UpdateInfo) => void;
  onNavigate: (route: RouteId) => void;
}

const HOTKEY_LABELS: Record<string, string> = {
  reset_card: 'Сброс карточки 5x6',
  toggle_minimal: 'Компактный режим оверлея',
  toggle_overlay: 'Пауза / скрытие оверлея',
  calibrate: 'Калибровка рамкой 5x6',
  toggle_panel: 'Показать / скрыть панель',
  toggle_map: 'Открыть / скрыть Карту Зоны',
  toggle_map_clickthrough: 'Сквозные клики Карты Зоны',
};

export function SettingsPage({
  config,
  onUpdateConfig,
  onOpenOnboarding,
  onUpdateFound,
  onNavigate,
}: SettingsPageProps) {
  const [draft, setDraft] = useState<AppConfig>(config);
  const [dbMeta, setDbMeta] = useState<DbMeta | null>(null);
  const [syncingDb, setSyncingDb] = useState(false);
  const [checkingUpd, setCheckingUpd] = useState(false);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    setDraft(config);
  }, [config]);

  useEffect(() => {
    api.dbGetMeta().then(setDbMeta);
  }, []);

  const save = async () => {
    await onUpdateConfig(draft);
    setNotice('Настройки сохранены (атомарная запись в data/config.json)');
  };

  return (
    <div className="stack">
      <div className="row-between">
        <div className="row">
          {notice && <span className="pda-tag ok">{notice}</span>}
        </div>
        <div className="row">
          <button className="pda-btn" onClick={onOpenOnboarding}>
            <Sliders size={13} strokeWidth={1.6} />
            Пройти мастер настройки заново
          </button>
          <button
            className="pda-btn"
            disabled={checkingUpd}
            onClick={async () => {
              setCheckingUpd(true);
              try {
                const info = await api.checkUpdates();
                if (info) onUpdateFound(info);
                else setNotice('Установлена актуальная версия STALZONE MASTER v2.0.0');
              } finally {
                setCheckingUpd(false);
              }
            }}
          >
            <ArrowDownToLine size={13} strokeWidth={1.6} />
            Проверить обновления
          </button>
          <button className="pda-btn" onClick={() => onNavigate('diagnostics')}>
            <Bug size={13} strokeWidth={1.6} />
            Баг-репорт
          </button>
          <button className="pda-btn primary" onClick={save}>
            <Save size={13} strokeWidth={1.7} />
            Сохранить настройки
          </button>
        </div>
      </div>

      <div className="grid-2">
        {/* Theme, Snowfall & Optimization */}
        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">Оформление КПК и Оптимизация</span>
          </div>

          <div className="grid-2">
            <div>
              <label className="pda-label">Тема интерфейса</label>
              <select
                className="pda-select"
                style={{ width: '100%' }}
                value={draft.theme}
                onChange={(e) => setDraft({ ...draft, theme: e.target.value as ThemeMode })}
              >
                <option value="winter">STALZONE PDA (Тёмно-стальной)</option>
                <option value="dark">Строгий графит</option>
              </select>
            </div>

            <div>
              <label className="pda-label">Фоновый снегопад</label>
              <select
                className="pda-select"
                style={{ width: '100%' }}
                value={draft.snowfall_enabled ? draft.snowfall_intensity : 'off'}
                onChange={(e) => {
                  if (e.target.value === 'off') setDraft({ ...draft, snowfall_enabled: false });
                  else
                    setDraft({
                      ...draft,
                      snowfall_enabled: true,
                      snowfall_intensity: e.target.value as SnowfallIntensity,
                    });
                }}
              >
                <option value="off">Выключен</option>
                <option value="light">Лёгкий</option>
                <option value="medium">Умеренный</option>
                <option value="blizzard">Метель</option>
              </select>
            </div>
          </div>

          <div className="stack" style={{ gap: 10, paddingTop: 4 }}>
            <label
              className="pda-switch"
              onClick={() => setDraft({ ...draft, ultra_light_tray: !draft.ultra_light_tray })}
            >
              <span className={`pda-switch-track ${draft.ultra_light_tray ? 'on' : ''}`}>
                <span className="pda-switch-thumb" />
              </span>
              <span>Ультра-лёгкий трей (выгрузка WebView2 при скрытии -&gt; ~15–22 МБ RAM)</span>
            </label>

            <label
              className="pda-switch"
              onClick={() => setDraft({ ...draft, sleep_when_game_closed: !draft.sleep_when_game_closed })}
            >
              <span className={`pda-switch-track ${draft.sleep_when_game_closed ? 'on' : ''}`}>
                <span className="pda-switch-thumb" />
              </span>
              <span>Сон CV-захвата, когда STALZONE закрыт или свёрнут (0% CPU)</span>
            </label>

            <label
              className="pda-switch"
              onClick={() => setDraft({ ...draft, check_updates_on_startup: !draft.check_updates_on_startup })}
            >
              <span className={`pda-switch-track ${draft.check_updates_on_startup ? 'on' : ''}`}>
                <span className="pda-switch-thumb" />
              </span>
              <span>Проверять обновления на GitHub Releases при запуске</span>
            </label>
          </div>
        </div>

        {/* EXBO Database & Official Public API */}
        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">
              <Database size={14} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
              База EXBO и Public API
            </span>
            <button
              className="pda-btn sm accent"
              disabled={syncingDb}
              onClick={async () => {
                setSyncingDb(true);
                try {
                  const meta = await api.dbSyncFromGithub();
                  setDbMeta(meta);
                  setNotice(`База EXBO обновлена: ${meta.items_count} предметов (${meta.commit_sha})`);
                } finally {
                  setSyncingDb(false);
                }
              }}
            >
              <RefreshCw size={12} strokeWidth={1.6} />
              {syncingDb ? 'Обновление...' : 'Обновить базу EXBO'}
            </button>
          </div>

          {dbMeta && (
            <div className="grid-2" style={{ gap: 8 }}>
              <div className="pda-kpi" style={{ background: 'var(--bg)' }}>
                <div className="pda-kpi-label">Предметов в снимке</div>
                <div className="pda-kpi-value" style={{ fontSize: 17 }}>
                  {dbMeta.items_count.toLocaleString('ru-RU')}
                </div>
                <div className="pda-kpi-sub mono">
                  {dbMeta.barter_settlements} баз · {dbMeta.load_time_ms.toFixed(1)} мс
                </div>
              </div>
              <div className="pda-kpi" style={{ background: 'var(--bg)' }}>
                <div className="pda-kpi-label">Синхронизация Apache-2.0</div>
                <div className="pda-kpi-value mono" style={{ fontSize: 15 }}>
                  {dbMeta.commit_sha}
                </div>
                <div className="pda-kpi-sub mono">{dbMeta.synced_at}</div>
              </div>
            </div>
          )}

          <div>
            <label className="pda-label">Опциональный токен EXBO Public API (eapi.stalcraft.net)</label>
            <input
              type="password"
              className="pda-input mono"
              style={{ width: '100%' }}
              value={draft.exbo_api_token}
              onChange={(e) => setDraft({ ...draft, exbo_api_token: e.target.value })}
              placeholder="Bearer App Token (хранится только локально в data/config.json)"
            />
          </div>
        </div>
      </div>

      {/* Hotkeys Table */}
      <div className="pda-panel stack">
        <div className="pda-panel-header" style={{ marginBottom: 4 }}>
          <span className="pda-panel-title">
            <Keyboard size={14} strokeWidth={1.6} style={{ color: 'var(--accent)' }} />
            Глобальные хоткеи Win32 (RegisterHotKey)
          </span>
        </div>
        <div className="grid-2" style={{ gap: 8 }}>
          {Object.entries(HOTKEY_LABELS).map(([key, label]) => (
            <div
              key={key}
              className="row-between"
              style={{
                padding: '7px 10px',
                background: 'var(--bg)',
                border: '1px solid var(--border)',
                borderRadius: 'var(--radius)',
              }}
            >
              <span style={{ fontSize: 12.5 }}>{label}</span>
              <input
                className="pda-input mono"
                style={{ width: 130, textAlign: 'center' }}
                value={draft.hotkeys[key] ?? ''}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    hotkeys: { ...draft.hotkeys, [key]: e.target.value },
                  })
                }
              />
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
