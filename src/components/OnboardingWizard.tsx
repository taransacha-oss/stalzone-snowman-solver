import { useEffect, useState } from 'react';
import { Crosshair, ScanSearch } from 'lucide-react';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import { LANGUAGES, SERVERS, THEMES } from '../lib/options';
import type { AppConfig, DiagnosticsResult } from '../types/ipc';
import { Checks } from './Checks';
import { ScreenReadingChoice } from './ScreenReading';
import { attempt, Modal, Switch, Tabs, toast } from './ui';

interface OnboardingWizardProps {
  open: boolean;
  config: AppConfig;
  onUpdateConfig: (next: AppConfig) => Promise<void>;
  onClose: () => void;
}

const TITLES = [t('Язык и сервер'), t('Помощник снеговика'), t('Как это будет выглядеть')];

export function OnboardingWizard({ open, config, onUpdateConfig, onClose }: OnboardingWizardProps) {
  const [step, setStep] = useState(0);
  const [diag, setDiag] = useState<DiagnosticsResult | null>(null);

  useEffect(() => {
    if (open) setStep(0);
  }, [open]);

  useEffect(() => {
    if (!open || step !== 1) return;
    attempt(() => api.runDiagnostics()).then((d) => d && setDiag(d));
  }, [open, step, config.safe_manual_mode]);

  if (!open) return null;

  const finish = async () => {
    await onUpdateConfig({ ...config, onboarding_completed: true });
    onClose();
  };
  const set = (patch: Partial<AppConfig>) => onUpdateConfig({ ...config, ...patch });
  const keys = config.hotkeys;
  const problems = (diag?.checks ?? []).filter((c) => c.status !== 'ok');

  return (
    <Modal
      title={TITLES[step]}
      width={600}
      onClose={finish}
      footer={
        <>
          <span className="row grow" style={{ gap: 6 }} aria-label={t('Шаг {0} из {1}', step + 1, TITLES.length)}>
            {TITLES.map((title, i) => (
              <span
                key={title}
                style={{
                  width: i === step ? 22 : 7,
                  height: 7,
                  borderRadius: 7,
                  background: i === step ? 'var(--accent)' : 'var(--surface-3)',
                }}
              />
            ))}
          </span>
          {step > 0 && (
            <button className="pda-btn ghost" onClick={() => setStep(step - 1)}>
              {t('Назад')}
            </button>
          )}
          <button className="pda-btn primary" onClick={() => (step < 2 ? setStep(step + 1) : finish())}>
            {step < 2 ? t('Дальше') : t('Готово')}
          </button>
        </>
      }
    >
      {step === 0 && (
        <div className="stack" style={{ gap: 20 }}>
          <div>
            <span className="pda-label">{t('Язык')}</span>
            <Tabs value={config.language} options={LANGUAGES} onChange={(language) => set({ language })} />
          </div>
          <div>
            <span className="pda-label">{t('На каком сервере играешь')}</span>
            <Tabs value={config.server} options={SERVERS} onChange={(server) => set({ server })} />
          </div>
          <div className="small dim">
            {t('От сервера зависят предметы, обмены и цены. Всё можно поменять в настройках.')}
          </div>
        </div>
      )}

      {step === 1 && (
        <div className="stack" style={{ gap: 18 }}>
          <ScreenReadingChoice
            manual={config.safe_manual_mode}
            onChange={(manual) => attempt(() => api.snowmanSetSafeMode(manual)).then(() => set({ safe_manual_mode: manual }))}
          />
          {!config.safe_manual_mode && (
            <>
              {problems.length > 0 && <Checks checks={problems} />}
              <div className="muted">{t('Открой Снеговика в игре, и программа найдёт поле сама. Если не вышло, обведи его рамкой.')}</div>
              <div className="row">
                <button
                  className="pda-btn"
                  onClick={async () => {
                    const res = await attempt(() => api.snowmanTriggerAutodetect());
                    if (res) toast(res.message, res.detected ? 'ok' : 'info');
                  }}
                >
                  <ScanSearch size={17} />
                  {t('Найти поле')}
                </button>
                <button className="pda-btn" onClick={() => attempt(() => api.snowmanStartCalibrator())}>
                  <Crosshair size={17} />
                  {t('Обвести рамкой')}
                  <span className="pda-kbd">{keys.calibrate}</span>
                </button>
              </div>
            </>
          )}
        </div>
      )}

      {step === 2 && (
        <div className="stack" style={{ gap: 20 }}>
          <div>
            <span className="pda-label">{t('Тема')}</span>
            <Tabs value={config.theme} options={THEMES} onChange={(theme) => set({ theme })} />
          </div>
          <Switch
            checked={config.snowfall_enabled}
            label={t('Снег на фоне')}
            onChange={(v) => set({ snowfall_enabled: v })}
          />
          <div className="row" style={{ gap: 16 }}>
            {[
              [keys.toggle_panel, t('это окно')],
              [keys.toggle_overlay, t('пауза')],
              [keys.toggle_map, t('карта')],
            ].map(([key, label]) => (
              <span key={label} className="row muted" style={{ gap: 8 }}>
                <span className="pda-kbd">{key}</span>
                {label}
              </span>
            ))}
          </div>
          <div className="small dim">
            {t('Skhron делают игроки, а не EXBO. Программа бесплатная, официальной поддержки игры у неё нет.')}
          </div>
        </div>
      )}
    </Modal>
  );
}
