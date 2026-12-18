import { useEffect, useState } from 'react';
import { Compass, Eye, EyeOff, Ghost, PowerOff, Save } from 'lucide-react';
import { api, subscribeEvent } from '../lib/ipc';
import type { AppConfig, MapPreset, MapState } from '../types/ipc';

interface MapPageProps {
  config: AppConfig;
  onUpdateConfig: (next: AppConfig) => Promise<void>;
}

const PRESETS: Array<{ id: MapPreset; label: string; desc: string }> = [
  { id: 'pda_center', label: 'КПК по центру', desc: 'Полноразмерный тактический планшет 76% экрана' },
  { id: 'mini_tr', label: 'Мини-карта (Справа-вверх)', desc: 'Компактный угол для сквозного режима' },
  { id: 'mini_tl', label: 'Мини-карта (Слева-вверх)', desc: 'Компактный угол слева' },
  { id: 'custom', label: 'Пользовательская', desc: 'Запоминает последнее положение окна' },
];

export function MapPage({ config, onUpdateConfig }: MapPageProps) {
  const [mapState, setMapState] = useState<MapState | null>(null);
  const [urlInput, setUrlInput] = useState(config.map_url);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    api.mapGetState().then((st) => {
      setMapState(st);
      setUrlInput(st.url || config.map_url);
    });
    let unlisten: (() => void) | null = null;
    subscribeEvent<MapState>('map:state', (st) => {
      setMapState(st);
    }).then((fn) => {
      unlisten = fn;
    });
    return () => {
      if (unlisten) unlisten();
    };
  }, []);

  if (!mapState) return <div className="pda-panel">Загрузка контроллера карты...</div>;

  return (
    <div className="stack">
      {/* Live Engine Status & Primary Controls */}
      <div className="pda-panel row-between">
        <div className="row">
          <Compass size={18} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
          <div>
            <div className="row" style={{ gap: 8 }}>
              <span style={{ fontWeight: 700, fontSize: 13.5 }}>Движок Карты Зоны (WebView2 Lazy)</span>
              <span className={`pda-tag ${mapState.visible ? 'ok' : mapState.loaded ? 'accent' : ''}`}>
                {mapState.visible ? 'Активна (Отображается)' : mapState.loaded ? 'Спит в памяти' : 'Выгружена (0 МБ RAM)'}
              </span>
              {mapState.click_through && <span className="pda-tag gold">Сквозные клики (Ghost)</span>}
            </div>
            <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 2 }}>
              Открывается строго по требованию (<span className="mono">Alt+M</span>) и автоматически освобождает память при простое.
            </div>
          </div>
        </div>

        <div className="row">
          <button
            className="pda-btn primary"
            onClick={async () => setMapState(await api.mapToggle())}
          >
            {mapState.visible ? <EyeOff size={14} strokeWidth={1.7} /> : <Eye size={14} strokeWidth={1.7} />}
            {mapState.visible ? 'Скрыть карту (Alt+M)' : 'Показать карту (Alt+M)'}
          </button>

          <button
            className={`pda-btn ${mapState.click_through ? 'accent' : ''}`}
            onClick={async () => {
              const next = await api.mapSetClickThrough(!mapState.click_through);
              setMapState(next);
            }}
          >
            <Ghost size={14} strokeWidth={1.6} />
            Сквозные клики (Alt+Shift+M)
          </button>

          <button
            className="pda-btn danger"
            disabled={!mapState.loaded}
            onClick={async () => {
              setMapState(await api.mapUnloadEngine());
              setNotice('Процесс WebView2 карты выгружен, RAM освобождена');
            }}
          >
            <PowerOff size={14} strokeWidth={1.6} />
            Освободить RAM
          </button>
        </div>
      </div>

      {notice && <div className="pda-tag ok">{notice}</div>}

      <div className="grid-2">
        {/* Presets & Opacity */}
        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">Расположение и прозрачность</span>
          </div>

          <div className="grid-2" style={{ gap: 8 }}>
            {PRESETS.map((p) => (
              <button
                key={p.id}
                onClick={async () => {
                  const st = await api.mapApplyPreset(p.id);
                  setMapState(st);
                  await onUpdateConfig({ ...config, map_preset: p.id });
                }}
                style={{
                  textAlign: 'left',
                  padding: 10,
                  borderRadius: 'var(--radius)',
                  background: mapState.preset === p.id ? 'var(--accent-dim)' : 'var(--bg)',
                  border: mapState.preset === p.id ? '1px solid var(--accent)' : '1px solid var(--border)',
                  color: 'var(--text)',
                  cursor: 'pointer',
                }}
              >
                <div style={{ fontWeight: 600, fontSize: 12.5 }}>{p.label}</div>
                <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2 }}>{p.desc}</div>
              </button>
            ))}
          </div>

          <div>
            <div className="row-between">
              <label className="pda-label">Прозрачность окна карты</label>
              <span className="mono" style={{ fontSize: 12 }}>{Math.round(mapState.opacity * 100)}%</span>
            </div>
            <input
              type="range"
              min={30}
              max={100}
              value={Math.round(mapState.opacity * 100)}
              onChange={async (e) => {
                const val = Number(e.target.value) / 100;
                const st = await api.mapSetOpacity(val);
                setMapState(st);
                await onUpdateConfig({ ...config, map_opacity: val });
              }}
              style={{ width: '100%', accentColor: 'var(--accent)' }}
            />
          </div>

          <div>
            <label className="pda-label">Автовыгрузка WebView2 при скрытии (минут, 0 = выкл.)</label>
            <input
              type="number"
              min={0}
              max={60}
              className="pda-input mono"
              style={{ width: 120 }}
              value={config.map_auto_unload_minutes}
              onChange={(e) =>
                onUpdateConfig({ ...config, map_auto_unload_minutes: Math.max(0, Math.min(60, Number(e.target.value))) })
              }
            />
          </div>
        </div>

        {/* URL, Compact CSS & WDA */}
        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">Источник карты и защита захвата</span>
          </div>

          <div>
            <label className="pda-label">URL интерактивной карты</label>
            <div className="row">
              <input
                className="pda-input mono"
                style={{ flex: 1 }}
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="https://stalzone.wiki/maps"
              />
              <button
                className="pda-btn accent"
                onClick={async () => {
                  const st = await api.mapSetUrl(urlInput);
                  setMapState(st);
                  await onUpdateConfig({ ...config, map_url: urlInput });
                  setNotice('URL карты обновлён');
                }}
              >
                <Save size={13} strokeWidth={1.6} />
                Применить
              </button>
            </div>
          </div>

          <div className="stack" style={{ gap: 10, paddingTop: 6 }}>
            <label
              className="pda-switch"
              onClick={() => onUpdateConfig({ ...config, map_compact_css: !config.map_compact_css })}
            >
              <span className={`pda-switch-track ${config.map_compact_css ? 'on' : ''}`}>
                <span className="pda-switch-thumb" />
              </span>
              <span>Компактный режим CSS (скрывает шапку сайта для чистого полотна карты)</span>
            </label>

            <label
              className="pda-switch"
              onClick={() => onUpdateConfig({ ...config, map_exclude_capture: !config.map_exclude_capture })}
            >
              <span className={`pda-switch-track ${config.map_exclude_capture ? 'on' : ''}`}>
                <span className="pda-switch-thumb" />
              </span>
              <span>Скрывать карту от OBS / скриншотов (Win32 WDA_EXCLUDEFROMCAPTURE)</span>
            </label>
          </div>

          <div
            style={{
              marginTop: 'auto',
              padding: 10,
              background: 'var(--bg)',
              border: '1px solid var(--border)',
              borderRadius: 'var(--radius)',
              fontSize: 11.5,
              color: 'var(--text-muted)',
            }}
          >
            Профиль WebView2 хранится локально в <span className="mono">data/web_profile/</span> — маркеры, фильтры и масштаб сохраняются между запусками.
          </div>
        </div>
      </div>
    </div>
  );
}
