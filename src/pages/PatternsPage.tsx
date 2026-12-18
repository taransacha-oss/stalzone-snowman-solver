import { useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { api } from '../lib/ipc';
import type { AppConfig, PatternAnalysis } from '../types/ipc';

interface PatternsPageProps {
  config: AppConfig;
  onUpdateConfig: (next: AppConfig) => Promise<void>;
}

const COL_LABELS = ['A', 'B', 'C', 'D', 'E', 'F'];

export function PatternsPage({ config, onUpdateConfig }: PatternsPageProps) {
  const [data, setData] = useState<PatternAnalysis | null>(null);

  const load = async () => {
    setData(await api.snowmanGetPatterns());
  };

  useEffect(() => {
    load();
  }, []);

  if (!data) return <div className="pda-panel">Анализ паттернов...</div>;

  const maxFreq = Math.max(0.15, ...data.cell_frequencies);

  return (
    <div className="stack">
      <div className="pda-panel row-between">
        <div>
          <div style={{ fontWeight: 600, fontSize: 13 }}>{data.verdict}</div>
          <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginTop: 2 }}>
            Выборка: {data.sample_size} закрытых карточек · Хи-квадрат = {data.chi2_stat.toFixed(2)} (p = {data.chi2_p_value.toFixed(3)})
          </div>
        </div>
        <div className="row">
          <label
            className="pda-switch"
            onClick={() => onUpdateConfig({ ...config, use_adaptive_prior: !config.use_adaptive_prior })}
          >
            <span className={`pda-switch-track ${config.use_adaptive_prior ? 'on' : ''}`}>
              <span className="pda-switch-thumb" />
            </span>
            <span style={{ fontSize: 12 }}>Эмпирический приор</span>
          </label>
          <button className="pda-btn sm" onClick={load}>
            <RefreshCw size={13} strokeWidth={1.6} />
            Пересчитать
          </button>
        </div>
      </div>

      <div className="split-main-side">
        <div className="pda-panel stack">
          <div className="pda-panel-header">
            <span className="pda-panel-title">Тепловая карта выпадений жёлтых 5x6</span>
            <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
              Ожидание: 13.3% / клетку
            </span>
          </div>
          <div className="snowman-board">
            {data.cell_frequencies.map((freq, idx) => {
              const z = data.cell_z_scores[idx] ?? 0;
              const intensity = Math.min(1, freq / maxFreq);
              const bg =
                z > 0.6
                  ? `rgba(217, 154, 43, ${(0.14 + intensity * 0.35).toFixed(2)})`
                  : z < -0.5
                    ? `rgba(77, 136, 196, ${(0.12 + intensity * 0.25).toFixed(2)})`
                    : `rgba(133, 146, 166, ${(0.08 + intensity * 0.16).toFixed(2)})`;
              return (
                <div
                  key={idx}
                  className="snowman-cell"
                  style={{ background: bg, cursor: 'default' }}
                >
                  <span className="snowman-cell-coord">
                    {COL_LABELS[idx % 6]}
                    {Math.floor(idx / 6) + 1}
                  </span>
                  <span className="mono" style={{ fontSize: 13, fontWeight: 700 }}>
                    {(freq * 100).toFixed(1)}%
                  </span>
                  <span className="mono" style={{ fontSize: 10, color: z >= 0 ? 'var(--gold-bright)' : 'var(--accent)' }}>
                    z {z >= 0 ? `+${z.toFixed(1)}` : z.toFixed(1)}
                  </span>
                </div>
              );
            })}
          </div>
        </div>

        <div className="stack">
          <div className="pda-panel stack">
            <div className="pda-panel-header" style={{ marginBottom: 4 }}>
              <span className="pda-panel-title">Разбивка по зонам</span>
            </div>
            {[
              { label: 'Углы (4 клетки)', val: data.zone_rates.corners },
              { label: 'Края (14 клеток)', val: data.zone_rates.edges },
              { label: 'Центр (12 клеток)', val: data.zone_rates.center },
            ].map((z) => (
              <div key={z.label} className="stack" style={{ gap: 4 }}>
                <div className="row-between" style={{ fontSize: 12 }}>
                  <span>{z.label}</span>
                  <span className="mono">{(z.val * 100).toFixed(2)}%</span>
                </div>
                <div className="pda-bar-track">
                  <div className="pda-bar-fill" style={{ width: `${Math.min(100, z.val * 500)}%` }} />
                </div>
              </div>
            ))}
          </div>

          <div className="pda-panel stack">
            <div className="pda-panel-header" style={{ marginBottom: 4 }}>
              <span className="pda-panel-title">K-Fold кросс-валидация и кластеризация</span>
            </div>
            <div className="row-between">
              <span style={{ color: 'var(--text-muted)' }}>Равномерный приор EV</span>
              <span className="mono" style={{ fontWeight: 700 }}>{data.kfold_uniform_ev.toFixed(3)}</span>
            </div>
            <div className="row-between">
              <span style={{ color: 'var(--text-muted)' }}>Адаптивный приор EV</span>
              <span className="mono" style={{ fontWeight: 700, color: data.kfold_adaptive_ev < data.kfold_uniform_ev ? 'var(--ok)' : 'var(--text)' }}>
                {data.kfold_adaptive_ev.toFixed(3)}
              </span>
            </div>
            <div className="row-between">
              <span style={{ color: 'var(--text-muted)' }}>Индекс кластеризации (соседи)</span>
              <span className="mono">{data.clustering_score.toFixed(2)}</span>
            </div>
            <div className="row-between">
              <span style={{ color: 'var(--text-muted)' }}>Повтор позиций подряд</span>
              <span className="mono">{(data.consecutive_repeat_rate * 100).toFixed(1)}%</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
