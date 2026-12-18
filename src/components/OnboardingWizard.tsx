import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Crosshair,
  RefreshCw,
  ScanSearch,
  Sliders,
  X,
} from 'lucide-react';
import { api } from '../lib/ipc';
import type { AppConfig, DiagnosticsResult, GameMode, SnowfallIntensity, ThemeMode } from '../types/ipc';

interface OnboardingWizardProps {
  open: boolean;
  config: AppConfig;
  onUpdateConfig: (next: AppConfig) => Promise<void>;
  onClose: () => void;
}

export function OnboardingWizard({ open, config, onUpdateConfig, onClose }: OnboardingWizardProps) {
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [diag, setDiag] = useState<DiagnosticsResult | null>(null);
  const [checking, setChecking] = useState(false);
  const [detectMsg, setDetectMsg] = useState('');
  const [draft, setDraft] = useState<AppConfig>(config);

  useEffect(() => {
    setDraft(config);
  }, [config]);

  const runDiag = async () => {
    setChecking(true);
    try {
      const res = await api.runDiagnostics();
      setDiag(res);
    } finally {
      setChecking(false);
    }
  };

  useEffect(() => {
    if (open) {
      setStep(1);
      setDetectMsg('');
      runDiag();
    }
  }, [open]);

  if (!open) return null;

  const finish = async () => {
    await onUpdateConfig({ ...draft, onboarding_completed: true });
    onClose();
  };

  return (
    <div className="pda-modal-backdrop">
      <div className="pda-modal" style={{ maxWidth: 640 }}>
        <div className="pda-modal-header">
          <div className="row">
            <Sliders size={16} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
            <span style={{ fontWeight: 600, fontSize: 13.5 }}>Мастер автонастройки STALZONE MASTER</span>
            <span className="pda-tag accent mono">Шаг {step} / 3</span>
          </div>
          <button className="pda-btn icon-only sm" onClick={onClose}>
            <X size={14} strokeWidth={1.6} />
          </button>
        </div>

        <div className="pda-modal-body stack">
          {/* Step indicators */}
          <div className="grid-3" style={{ gap: 8 }}>
            {[
              { n: 1, title: '1. Диагностика среды' },
              { n: 2, title: '2. Режим и сетка 5x6' },
              { n: 3, title: '3. КПК и оптимизация' },
            ].map((s) => (
              <div
                key={s.n}
                style={{
                  padding: '7px 10px',
                  borderRadius: 'var(--radius)',
                  border: step === s.n ? '1px solid var(--accent-border)' : '1px solid var(--border)',
                  background: step === s.n ? 'var(--accent-dim)' : 'var(--bg)',
                  color: step >= s.n ? 'var(--text)' : 'var(--text-dim)',
                  fontSize: 11.5,
                  fontWeight: 600,
                }}
              >
                {s.title}
              </div>
            ))}
          </div>

          {step === 1 && (
            <div className="stack">
              <div className="row-between">
                <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>
                  Пассивная проверка окна STALZONE, масштаба DPI, WDA_EXCLUDEFROMCAPTURE и хоткеев (без вмешательства в процесс).
                </span>
                <button className="pda-btn sm" onClick={runDiag} disabled={checking}>
                  <RefreshCw size={13} strokeWidth={1.6} />
                  Перепроверить
                </button>
              </div>
              <div className="stack" style={{ gap: 6 }}>
                {(diag?.checks ?? []).map((chk) => (
                  <div
                    key={chk.id}
                    className="row-between"
                    style={{
                      padding: '9px 11px',
                      background: 'var(--bg)',
                      border: '1px solid var(--border)',
                      borderRadius: 'var(--radius)',
                    }}
                  >
                    <div className="row">
                      {chk.status === 'ok' ? (
                        <CheckCircle2 size={15} strokeWidth={1.7} style={{ color: 'var(--ok)' }} />
                      ) : (
                        <AlertTriangle size={15} strokeWidth={1.7} style={{ color: 'var(--gold)' }} />
                      )}
                      <div>
                        <div style={{ fontWeight: 600, fontSize: 12.5 }}>{chk.label}</div>
                        <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>{chk.detail}</div>
                      </div>
                    </div>
                    <span className={`pda-tag ${chk.status === 'ok' ? 'ok' : chk.status === 'warn' ? 'gold' : 'danger'}`}>
                      {chk.status === 'ok' ? 'OK' : chk.status === 'warn' ? 'Внимание' : 'Ошибка'}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {step === 2 && (
            <div className="stack">
              <div>
                <div className="pda-label">Режим лотереи</div>
                <div className="grid-3">
                  {(
                    [
                      { id: 'auto', title: 'Автоопределение', desc: 'Снеговик x1 / Турбовик x10' },
                      { id: 'snowman', title: 'Снеговик x1', desc: '1 уголь за ячейку' },
                      { id: 'turbovik', title: 'Турбовик x10', desc: '10 углей за ячейку' },
                    ] as Array<{ id: GameMode; title: string; desc: string }>
                  ).map((m) => (
                    <button
                      key={m.id}
                      onClick={() => setDraft({ ...draft, game_mode: m.id })}
                      style={{
                        textAlign: 'left',
                        padding: 10,
                        borderRadius: 'var(--radius)',
                        background: draft.game_mode === m.id ? 'var(--accent-dim)' : 'var(--bg)',
                        border: draft.game_mode === m.id ? '1px solid var(--accent)' : '1px solid var(--border)',
                        color: 'var(--text)',
                        cursor: 'pointer',
                      }}
                    >
                      <div style={{ fontWeight: 600, fontSize: 12.5 }}>{m.title}</div>
                      <div style={{ fontSize: 11, color: 'var(--text-muted)', marginTop: 2 }}>{m.desc}</div>
                    </button>
                  ))}
                </div>
              </div>

              <div className="pda-panel" style={{ background: 'var(--bg)' }}>
                <div style={{ fontWeight: 600, fontSize: 12.5, marginBottom: 6 }}>Калибровка сетки 5x6</div>
                <div style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 10 }}>
                  Откройте окно лотереи в STALZONE и нажмите автоопределение, либо выделите рамку вручную клавишей <span className="mono">F9</span>.
                </div>
                <div className="row">
                  <button
                    className="pda-btn primary"
                    onClick={async () => {
                      const res = await api.snowmanTriggerAutodetect();
                      setDetectMsg(res.message);
                    }}
                  >
                    <ScanSearch size={14} strokeWidth={1.7} />
                    Автоопределить сетку 5x6
                  </button>
                  <button
                    className="pda-btn"
                    onClick={async () => {
                      const res = await api.snowmanStartCalibrator();
                      setDetectMsg(res.message);
                    }}
                  >
                    <Crosshair size={14} strokeWidth={1.7} />
                    Калибровка рамкой (F9)
                  </button>
                </div>
                {detectMsg && (
                  <div className="pda-tag ok" style={{ marginTop: 10 }}>
                    {detectMsg}
                  </div>
                )}
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="stack">
              <div className="grid-2">
                <div>
                  <div className="pda-label">Тема интерфейса КПК</div>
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
                  <div className="pda-label">Снегопад на фоне</div>
                  <select
                    className="pda-select"
                    style={{ width: '100%' }}
                    value={draft.snowfall_enabled ? draft.snowfall_intensity : 'off'}
                    onChange={(e) => {
                      if (e.target.value === 'off') {
                        setDraft({ ...draft, snowfall_enabled: false });
                      } else {
                        setDraft({
                          ...draft,
                          snowfall_enabled: true,
                          snowfall_intensity: e.target.value as SnowfallIntensity,
                        });
                      }
                    }}
                  >
                    <option value="off">Отключен (0% GPU)</option>
                    <option value="light">Лёгкий</option>
                    <option value="medium">Умеренный</option>
                    <option value="blizzard">Метель</option>
                  </select>
                </div>
              </div>

              <div className="pda-panel stack" style={{ background: 'var(--bg)', gap: 10 }}>
                <label className="pda-switch" onClick={() => setDraft({ ...draft, ultra_light_tray: !draft.ultra_light_tray })}>
                  <span className={`pda-switch-track ${draft.ultra_light_tray ? 'on' : ''}`}>
                    <span className="pda-switch-thumb" />
                  </span>
                  <span>Ультра-лёгкий трей (выгрузка WebView2 при скрытии окна -&gt; ~15–22 МБ RAM)</span>
                </label>

                <label
                  className="pda-switch"
                  onClick={() => setDraft({ ...draft, sleep_when_game_closed: !draft.sleep_when_game_closed })}
                >
                  <span className={`pda-switch-track ${draft.sleep_when_game_closed ? 'on' : ''}`}>
                    <span className="pda-switch-thumb" />
                  </span>
                  <span>Сон CV-захвата, когда окно STALZONE закрыто или свёрнуто (0% CPU)</span>
                </label>

                <div style={{ fontSize: 11.5, color: 'var(--text-muted)', paddingTop: 4, borderTop: '1px solid var(--border)' }}>
                  Быстрые клавиши: <span className="mono">F10</span> панель · <span className="mono">F8</span> пауза оверлея ·{' '}
                  <span className="mono">Alt+M</span> Карта Зоны · <span className="mono">Alt+Shift+M</span> сквозные клики карты ·{' '}
                  <span className="mono">Ctrl+K</span> поиск по базе.
                </div>
              </div>
            </div>
          )}
        </div>

        <div className="pda-modal-footer">
          {step > 1 && (
            <button className="pda-btn" onClick={() => setStep((s) => (s === 3 ? 2 : 1))}>
              Назад
            </button>
          )}
          {step < 3 ? (
            <button className="pda-btn primary" onClick={() => setStep((s) => (s === 1 ? 2 : 3))}>
              Далее
            </button>
          ) : (
            <button className="pda-btn primary" onClick={finish}>
              Завершить и сохранить
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
