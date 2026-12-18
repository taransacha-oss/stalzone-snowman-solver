import { useEffect, useState } from 'react';
import { Copy, MousePointerClick } from 'lucide-react';
import { api } from '../lib/ipc';
import type { SensitivityResult } from '../types/ipc';

const GAMES = [
  { id: 'stalzone', label: 'STALZONE / STALCRAFT' },
  { id: 'cs2', label: 'Counter-Strike 2' },
  { id: 'valorant', label: 'Valorant' },
  { id: 'apex', label: 'Apex Legends' },
  { id: 'warzone', label: 'Call of Duty: Warzone' },
  { id: 'overwatch', label: 'Overwatch 2' },
];

export function SensitivityPage() {
  const [sourceGame, setSourceGame] = useState('cs2');
  const [sens, setSens] = useState(1.25);
  const [dpi, setDpi] = useState(800);
  const [res, setRes] = useState<SensitivityResult | null>(null);
  const [copiedKey, setCopiedKey] = useState('');

  useEffect(() => {
    api.calcSensitivity(sourceGame, sens, dpi).then(setRes);
  }, [sourceGame, sens, dpi]);

  const copyVal = (key: string, val: number) => {
    navigator.clipboard?.writeText(String(val));
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(''), 1200);
  };

  return (
    <div className="stack">
      <div className="pda-panel grid-3">
        <div>
          <label className="pda-label">Исходная игра</label>
          <select
            className="pda-select"
            style={{ width: '100%' }}
            value={sourceGame}
            onChange={(e) => setSourceGame(e.target.value)}
          >
            {GAMES.map((g) => (
              <option key={g.id} value={g.id}>
                {g.label}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="pda-label">Чувствительность в игре</label>
          <input
            type="number"
            step="0.01"
            min="0.01"
            className="pda-input mono"
            style={{ width: '100%' }}
            value={sens}
            onChange={(e) => setSens(Math.max(0.01, Number(e.target.value)))}
          />
        </div>

        <div>
          <label className="pda-label">DPI мыши</label>
          <input
            type="number"
            step="50"
            min="100"
            className="pda-input mono"
            style={{ width: '100%' }}
            value={dpi}
            onChange={(e) => setDpi(Math.max(100, Number(e.target.value)))}
          />
        </div>
      </div>

      {res && (
        <>
          <div className="pda-kpi-grid">
            <div className="pda-kpi">
              <div className="pda-kpi-label">Чувствительность STALZONE</div>
              <div className="pda-kpi-value" style={{ color: 'var(--gold-bright)' }}>
                {res.stalzone_sens}
              </div>
              <div className="pda-kpi-sub mono">eDPI: {Math.round(res.stalzone_sens * dpi)}</div>
            </div>
            <div className="pda-kpi">
              <div className="pda-kpi-label">Дистанция разворота 360°</div>
              <div className="pda-kpi-value">{res.cm_per_360} см</div>
              <div className="pda-kpi-sub mono">{res.in_per_360} дюймов / 360°</div>
            </div>
          </div>

          <div className="pda-panel">
            <div className="pda-panel-header">
              <span className="pda-panel-title">
                <MousePointerClick size={14} strokeWidth={1.6} style={{ color: 'var(--accent)' }} />
                Двусторонний пересчёт по играм
              </span>
            </div>
            <div className="pda-table-wrap">
              <table className="pda-table">
                <thead>
                  <tr>
                    <th>Игра</th>
                    <th>Эквивалентная чувствительность</th>
                    <th style={{ textAlign: 'right' }}>Копировать</th>
                  </tr>
                </thead>
                <tbody>
                  {GAMES.map((g) => {
                    const val = res.conversions[g.id] ?? 0;
                    return (
                      <tr key={g.id}>
                        <td style={{ fontWeight: g.id === 'stalzone' ? 700 : 500, color: g.id === 'stalzone' ? 'var(--gold-bright)' : 'var(--text)' }}>
                          {g.label}
                        </td>
                        <td className="mono" style={{ fontSize: 13.5, fontWeight: 700 }}>
                          {val}
                        </td>
                        <td style={{ textAlign: 'right' }}>
                          <button className="pda-btn sm" onClick={() => copyVal(g.id, val)}>
                            <Copy size={12} strokeWidth={1.6} />
                            {copiedKey === g.id ? 'Скопировано' : 'Копия'}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
