import { useEffect, useState } from 'react';
import { Coins } from 'lucide-react';
import { api } from '../lib/ipc';
import type { EconomyResult } from '../types/ipc';

export function EconomyPage() {
  const [tab, setTab] = useState<'battlepass' | 'arsenal' | 'donate'>('battlepass');
  const [bp, setBp] = useState({ current_level: 140, target_level: 500, points_per_level: 1000, daily_points: 4500 });
  const [ars, setArs] = useState({ current_rep: 2400, target_rep: 12000, rub_per_rep: 850 });
  const [don, setDon] = useState({ stalcoins: 1000, auction_price: 1450000, tax_pct: 5 });
  const [result, setResult] = useState<EconomyResult | null>(null);

  useEffect(() => {
    if (tab === 'battlepass') api.calcBattlepass(bp).then(setResult);
    else if (tab === 'arsenal') api.calcArsenal(ars).then(setResult);
    else api.calcDonate(don).then(setResult);
  }, [tab, bp, ars, don]);

  return (
    <div className="stack">
      <div className="pda-tabs" style={{ alignSelf: 'flex-start' }}>
        <button className={`pda-tab ${tab === 'battlepass' ? 'active' : ''}`} onClick={() => setTab('battlepass')}>
          Боевой пропуск (БП)
        </button>
        <button className={`pda-tab ${tab === 'arsenal' ? 'active' : ''}`} onClick={() => setTab('arsenal')}>
          Репутация Арсенала
        </button>
        <button className={`pda-tab ${tab === 'donate' ? 'active' : ''}`} onClick={() => setTab('donate')}>
          Донат / STALCOINS ROI
        </button>
      </div>

      <div className="split-main-side">
        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">
              <Coins size={14} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
              Параметры расчёта
            </span>
          </div>

          {tab === 'battlepass' && (
            <div className="grid-2">
              <div>
                <label className="pda-label">Текущий уровень БП</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={bp.current_level}
                  onChange={(e) => setBp({ ...bp, current_level: Math.max(0, Number(e.target.value)) })}
                />
              </div>
              <div>
                <label className="pda-label">Целевой уровень БП</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={bp.target_level}
                  onChange={(e) => setBp({ ...bp, target_level: Math.max(1, Number(e.target.value)) })}
                />
              </div>
              <div>
                <label className="pda-label">Очков за 1 уровень</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={bp.points_per_level}
                  onChange={(e) => setBp({ ...bp, points_per_level: Math.max(100, Number(e.target.value)) })}
                />
              </div>
              <div>
                <label className="pda-label">Фарм очков в день</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={bp.daily_points}
                  onChange={(e) => setBp({ ...bp, daily_points: Math.max(100, Number(e.target.value)) })}
                />
              </div>
            </div>
          )}

          {tab === 'arsenal' && (
            <div className="grid-2">
              <div>
                <label className="pda-label">Текущая репутация</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={ars.current_rep}
                  onChange={(e) => setArs({ ...ars, current_rep: Math.max(0, Number(e.target.value)) })}
                />
              </div>
              <div>
                <label className="pda-label">Целевая репутация</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={ars.target_rep}
                  onChange={(e) => setArs({ ...ars, target_rep: Math.max(0, Number(e.target.value)) })}
                />
              </div>
              <div style={{ gridColumn: '1 / -1' }}>
                <label className="pda-label">Средняя цена 1 ед. репутации (руб.)</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={ars.rub_per_rep}
                  onChange={(e) => setArs({ ...ars, rub_per_rep: Math.max(1, Number(e.target.value)) })}
                />
              </div>
            </div>
          )}

          {tab === 'donate' && (
            <div className="grid-2">
              <div>
                <label className="pda-label">Стоимость лота (STALCOINS)</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={don.stalcoins}
                  onChange={(e) => setDon({ ...don, stalcoins: Math.max(1, Number(e.target.value)) })}
                />
              </div>
              <div>
                <label className="pda-label">Цена продажи на аукционе (руб.)</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={don.auction_price}
                  onChange={(e) => setDon({ ...don, auction_price: Math.max(0, Number(e.target.value)) })}
                />
              </div>
              <div style={{ gridColumn: '1 / -1' }}>
                <label className="pda-label">Комиссия аукциона (%)</label>
                <input
                  type="number"
                  className="pda-input mono"
                  style={{ width: '100%' }}
                  value={don.tax_pct}
                  onChange={(e) => setDon({ ...don, tax_pct: Math.min(25, Math.max(0, Number(e.target.value))) })}
                />
              </div>
            </div>
          )}
        </div>

        {result && (
          <div className="pda-panel stack">
            <div className="pda-kpi" style={{ background: 'var(--bg)' }}>
              <div className="pda-kpi-label">{result.headline_label}</div>
              <div className="pda-kpi-value" style={{ color: 'var(--gold-bright)', fontSize: 26 }}>
                {result.headline_value}
              </div>
            </div>

            <div className="stack" style={{ gap: 7 }}>
              {result.rows.map((r) => (
                <div
                  key={r.label}
                  className="row-between"
                  style={{
                    padding: '8px 10px',
                    background: 'var(--bg)',
                    border: '1px solid var(--border)',
                    borderRadius: 'var(--radius)',
                  }}
                >
                  <span style={{ color: 'var(--text-muted)' }}>{r.label}</span>
                  <span
                    className="mono"
                    style={{
                      fontWeight: 700,
                      color:
                        r.accent === 'ok'
                          ? 'var(--ok)'
                          : r.accent === 'gold'
                            ? 'var(--gold-bright)'
                            : r.accent === 'danger'
                              ? 'var(--danger)'
                              : 'var(--text)',
                    }}
                  >
                    {r.value}
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
