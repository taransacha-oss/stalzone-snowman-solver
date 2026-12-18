import { useEffect, useState } from 'react';
import { Cpu, Play } from 'lucide-react';
import { api } from '../lib/ipc';
import type { BenchmarkResult } from '../types/ipc';

export function SimulatorPage() {
  const [games, setGames] = useState(500);
  const [running, setRunning] = useState(false);
  const [res, setRes] = useState<BenchmarkResult | null>(null);

  const run = async (count: number) => {
    setRunning(true);
    try {
      setRes(await api.snowmanRunBenchmark(count));
    } finally {
      setRunning(false);
    }
  };

  useEffect(() => {
    run(500);
  }, []);

  const keys = Array.from({ length: 24 }, (_, i) => String(i + 6));
  const maxVal = res
    ? Math.max(
        1,
        ...keys.map((k) =>
          Math.max(
            res.solver_histogram[k] ?? 0,
            res.diamond_histogram[k] ?? 0,
            res.random_histogram[k] ?? 0,
          ),
        ),
      )
    : 1;

  return (
    <div className="stack">
      <div className="pda-panel row-between">
        <div className="row">
          <Cpu size={16} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
          <span style={{ fontWeight: 600 }}>Многопоточный Rust-симулятор (Rayon + Exact DP)</span>
          <div className="pda-tabs" style={{ marginLeft: 8 }}>
            {[100, 300, 500, 1000, 2000].map((n) => (
              <button
                key={n}
                className={`pda-tab mono ${games === n ? 'active' : ''}`}
                onClick={() => setGames(n)}
              >
                {n}
              </button>
            ))}
          </div>
        </div>
        <button className="pda-btn primary" disabled={running} onClick={() => run(games)}>
          <Play size={14} strokeWidth={1.8} />
          {running ? 'Вычисление...' : `Запустить ${games} игр`}
        </button>
      </div>

      {res && (
        <>
          <div className="pda-kpi-grid">
            <div className="pda-kpi">
              <div className="pda-kpi-label">Солвер (среднее / медиана)</div>
              <div className="pda-kpi-value" style={{ color: 'var(--gold-bright)' }}>
                {res.solver_mean.toFixed(2)} / {res.solver_median}
              </div>
              <div className="pda-kpi-sub mono">p95: {res.solver_p95} кликов</div>
            </div>
            <div className="pda-kpi">
              <div className="pda-kpi-label">Скорость Rust-ядра</div>
              <div className="pda-kpi-value" style={{ color: 'var(--ok)' }}>
                {res.solver_avg_ms_per_move.toFixed(2)} мс/ход
              </div>
              <div className="pda-kpi-sub mono">Всего: {res.elapsed_ms} мс на {res.games} игр</div>
            </div>
            <div className="pda-kpi">
              <div className="pda-kpi-label">Стратегия «Ромб»</div>
              <div className="pda-kpi-value">{res.diamond_mean.toFixed(2)}</div>
              <div className="pda-kpi-sub mono">
                Экономия: +{(res.diamond_mean - res.solver_mean).toFixed(2)} кл/карту
              </div>
            </div>
            <div className="pda-kpi">
              <div className="pda-kpi-label">Случайные клики</div>
              <div className="pda-kpi-value">{res.random_mean.toFixed(2)}</div>
              <div className="pda-kpi-sub mono">
                Экономия: +{(res.random_mean - res.solver_mean).toFixed(2)} кл/карту
              </div>
            </div>
          </div>

          <div className="pda-panel">
            <div className="pda-panel-header">
              <span className="pda-panel-title">Сравнение распределений кликов</span>
              <div className="row" style={{ fontSize: 11.5 }}>
                <span className="pda-tag gold">Солвер ({res.solver_mean.toFixed(2)})</span>
                <span className="pda-tag accent">Ромб ({res.diamond_mean.toFixed(2)})</span>
                <span className="pda-tag">Случайный ({res.random_mean.toFixed(2)})</span>
              </div>
            </div>

            <svg viewBox="0 0 740 210" style={{ width: '100%', height: 210 }}>
              {[0, 0.25, 0.5, 0.75, 1].map((t) => {
                const y = 178 - t * 148;
                return <line key={t} x1={28} y1={y} x2={726} y2={y} stroke="#242e40" strokeDasharray="2 3" />;
              })}
              {[
                { data: res.random_histogram, color: '#5c697d' },
                { data: res.diamond_histogram, color: '#4d88c4' },
                { data: res.solver_histogram, color: '#d99a2b' },
              ].map((series, sIdx) => (
                <polyline
                  key={sIdx}
                  fill="none"
                  stroke={series.color}
                  strokeWidth={sIdx === 2 ? 2.4 : 1.7}
                  points={keys
                    .map((k, idx) => {
                      const x = 32 + (idx / (keys.length - 1)) * 688;
                      const v = series.data[k] ?? 0;
                      const y = 178 - (v / maxVal) * 148;
                      return `${x.toFixed(1)},${y.toFixed(1)}`;
                    })
                    .join(' ')}
                />
              ))}
              {keys
                .filter((_, i) => i % 2 === 0)
                .map((k) => {
                  const idx = keys.indexOf(k);
                  const x = 32 + (idx / (keys.length - 1)) * 688;
                  return (
                    <text key={k} x={x} y={198} textAnchor="middle" fill="#8592a6" fontSize="10" fontFamily="monospace">
                      {k}
                    </text>
                  );
                })}
            </svg>
          </div>
        </>
      )}
    </div>
  );
}
