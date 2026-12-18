import { useEffect, useState } from 'react';
import { Hammer } from 'lucide-react';
import { api } from '../lib/ipc';
import type { UpgradeCalcResult } from '../types/ipc';

export function UpgradesPage() {
  const [kind, setKind] = useState<'gear' | 'artifact'>('gear');
  const [fromLevel, setFromLevel] = useState(0);
  const [toLevel, setToLevel] = useState(15);
  const [toolPrice, setToolPrice] = useState(28000);
  const [partPrice, setPartPrice] = useState(16500);
  const [result, setResult] = useState<UpgradeCalcResult | null>(null);

  useEffect(() => {
    const safeTo = Math.max(fromLevel + 1, toLevel);
    api.calcUpgrade(fromLevel, safeTo, kind, toolPrice, partPrice).then(setResult);
  }, [fromLevel, toLevel, kind, toolPrice, partPrice]);

  return (
    <div className="stack">
      <div className="pda-panel row-between">
        <div className="row" style={{ gap: 12 }}>
          <div className="pda-tabs">
            <button className={`pda-tab ${kind === 'gear' ? 'active' : ''}`} onClick={() => setKind('gear')}>
              <Hammer size={13} strokeWidth={1.6} style={{ marginRight: 5, verticalAlign: -2 }} />
              Снаряжение (+0..+15)
            </button>
            <button className={`pda-tab ${kind === 'artifact' ? 'active' : ''}`} onClick={() => setKind('artifact')}>
              Артефакт (+0..+15)
            </button>
          </div>

          <div>
            <label className="pda-label">С уровня</label>
            <input
              type="number"
              min={0}
              max={14}
              className="pda-input mono"
              style={{ width: 68 }}
              value={fromLevel}
              onChange={(e) => {
                const v = Math.min(14, Math.max(0, Number(e.target.value)));
                setFromLevel(v);
                if (toLevel <= v) setToLevel(Math.min(15, v + 1));
              }}
            />
          </div>

          <div>
            <label className="pda-label">До уровня</label>
            <input
              type="number"
              min={1}
              max={15}
              className="pda-input mono"
              style={{ width: 68 }}
              value={toLevel}
              onChange={(e) => setToLevel(Math.min(15, Math.max(fromLevel + 1, Number(e.target.value))))}
            />
          </div>

          <div>
            <label className="pda-label">{kind === 'gear' ? 'Цена инструмента' : 'Цена батареи/энергии'}</label>
            <input
              type="number"
              className="pda-input mono"
              style={{ width: 112 }}
              value={toolPrice}
              onChange={(e) => setToolPrice(Math.max(0, Number(e.target.value)))}
            />
          </div>

          <div>
            <label className="pda-label">{kind === 'gear' ? 'Цена запаски' : 'Цена катализатора'}</label>
            <input
              type="number"
              className="pda-input mono"
              style={{ width: 112 }}
              value={partPrice}
              onChange={(e) => setPartPrice(Math.max(0, Number(e.target.value)))}
            />
          </div>
        </div>
      </div>

      {result && (
        <>
          <div className="pda-kpi-grid">
            <div className="pda-kpi">
              <div className="pda-kpi-label">Ожидаемые затраты</div>
              <div className="pda-kpi-value" style={{ color: 'var(--gold-bright)' }}>
                {result.expected_cost.toLocaleString('ru-RU')}
              </div>
              <div className="pda-kpi-sub mono">рублей (среднее)</div>
            </div>
            <div className="pda-kpi">
              <div className="pda-kpi-label">С запасом (p90)</div>
              <div className="pda-kpi-value">{result.p90_cost.toLocaleString('ru-RU')}</div>
              <div className="pda-kpi-sub mono">~{result.p90_attempts} попыток</div>
            </div>
            <div className="pda-kpi">
              <div className="pda-kpi-label">Попытки (Средн. / Гарант)</div>
              <div className="pda-kpi-value">
                {result.expected_attempts} / {result.guaranteed_max_attempts}
              </div>
              <div className="pda-kpi-sub mono">с +{result.from_level} до +{result.to_level}</div>
            </div>
            <div className="pda-kpi">
              <div className="pda-kpi-label">Расходники (ожид.)</div>
              <div className="pda-kpi-value">{result.expected_tools} / {result.expected_parts}</div>
              <div className="pda-kpi-sub mono">
                {kind === 'gear' ? 'Инструменты / Запаски' : 'Энергия / Катализаторы'}
              </div>
            </div>
          </div>

          <div className="pda-panel">
            <div className="pda-panel-header">
              <span className="pda-panel-title">Таблица уровней и гарантов (Pity)</span>
            </div>
            <div className="pda-table-wrap">
              <table className="pda-table">
                <thead>
                  <tr>
                    <th>Уровень</th>
                    <th>Базовый шанс</th>
                    <th>Потолок гаранта</th>
                    <th>Ожидаемо попыток</th>
                    <th style={{ textAlign: 'right' }}>Ожидаемая цена</th>
                  </tr>
                </thead>
                <tbody>
                  {result.steps.map((s) => (
                    <tr key={s.level}>
                      <td className="mono" style={{ fontWeight: 700, color: s.level >= 11 ? 'var(--gold-bright)' : 'var(--text)' }}>
                        +{s.level}
                      </td>
                      <td className="mono">{s.base_chance_pct}%</td>
                      <td className="mono">{s.pity_cap}</td>
                      <td className="mono">{s.expected_tries}</td>
                      <td className="mono" style={{ textAlign: 'right' }}>
                        {s.expected_cost.toLocaleString('ru-RU')} руб.
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
