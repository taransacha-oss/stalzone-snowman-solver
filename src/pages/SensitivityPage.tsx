import { useEffect, useState } from 'react';
import { Copy } from 'lucide-react';
import { attempt, fmt, Kpi, NumberField, toast } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { SensitivityResult } from '../types/ipc';

const GAMES = [
  { id: 'stalzone', label: 'STALZONE' },
  { id: 'cs2', label: 'Counter-Strike 2' },
  { id: 'valorant', label: 'Valorant' },
  { id: 'apex', label: 'Apex Legends' },
  { id: 'warzone', label: 'Warzone' },
  { id: 'overwatch', label: 'Overwatch 2' },
];

export function SensitivityPage() {
  const [game, setGame] = useState('cs2');
  const [sens, setSens] = useState(1.25);
  const [dpi, setDpi] = useState(800);
  const [res, setRes] = useState<SensitivityResult | null>(null);

  useEffect(() => {
    let cancelled = false;
    attempt(() => api.calcSensitivity(game, sens, dpi)).then((r) => !cancelled && r && setRes(r));
    return () => {
      cancelled = true;
    };
  }, [game, sens, dpi]);

  const copy = async (label: string, value: number) => {
    await navigator.clipboard.writeText(String(value));
    toast(t('{0}: {1} скопировано', label, value));
  };

  return (
    <div className="split-main-side">
      <div className="pda-panel stack tight">
        <div className="muted" style={{ marginBottom: 6 }}>
          {t('Такая же чувствительность в других играх')}
        </div>
        {res &&
          GAMES.filter((g) => g.id !== game).map((g) => {
            const value = res.conversions[g.id] ?? 0;
            const main = g.id === 'stalzone';
            return (
              <button key={g.id} className={`tile ${main ? 'active' : ''}`} title={t('Скопировать')} onClick={() => copy(g.label, value)}>
                <span className="grow" style={{ fontWeight: main ? 650 : 500 }}>
                  {g.label}
                </span>
                <b className="mono" style={{ fontSize: main ? 26 : 19, color: main ? 'var(--accent)' : undefined }}>
                  {value}
                </b>
                <Copy size={16} color="var(--text-dim)" />
              </button>
            );
          })}
      </div>

      <div className="stack">
        <div className="pda-panel stack">
          <label>
            <span className="pda-label">{t('Из какой игры')}</span>
            <select className="pda-select" style={{ width: '100%' }} value={game} onChange={(e) => setGame(e.target.value)}>
              {GAMES.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.label}
                </option>
              ))}
            </select>
          </label>
          <div className="fields">
            <NumberField label={t('Чувствительность')} min={0.01} max={100} step={0.05} value={sens} onChange={setSens} />
            <NumberField label={t('DPI мыши')} min={100} max={32000} step={100} value={dpi} onChange={setDpi} />
          </div>
        </div>
        {res && <Kpi label={t('Полный оборот')} value={t('{0} см', fmt(res.cm_per_360, 1))} sub={t('столько вести мышь на 360°')} />}
      </div>
    </div>
  );
}
