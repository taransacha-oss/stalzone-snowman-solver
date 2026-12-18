import { useEffect, useState } from 'react';
import { Grid3X3 } from 'lucide-react';
import { attempt, Empty, fmt, Kpi, plural, signed, Switch } from '../components/ui';
import { cellCoord } from '../lib/board';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { AppConfig, PatternAnalysis } from '../types/ipc';

interface PatternsPageProps {
  config: AppConfig;
  onUpdateConfig: (next: AppConfig) => Promise<void>;
}

export function PatternsPage({ config, onUpdateConfig }: PatternsPageProps) {
  const [data, setData] = useState<PatternAnalysis | null>(null);

  useEffect(() => {
    attempt(() => api.snowmanGetPatterns()).then((d) => d && setData(d));
  }, []);

  if (!data) return null;
  if (data.sample_size === 0) {
    return (
      <div className="pda-panel">
        <Empty icon={Grid3X3}>{t('Закономерности появятся после первых закрытых карт.')}</Empty>
      </div>
    );
  }

  const peak = Math.max(0.01, ...data.cell_frequencies);

  return (
    <div className="split-main-side">
      <div className="pda-panel">
        <div className="pda-panel-header">
          <span className="pda-panel-title">{t('Где выпадают призы')}</span>
          <span className="small dim">{plural(data.sample_size, 'карта', 'карты', 'карт')}</span>
        </div>
        <div className="snowman-board">
          {data.cell_frequencies.map((freq, idx) => (
            <div
              key={idx}
              className="snowman-cell"
              title={t('{0}: отклонение {1} σ', cellCoord(idx), signed(data.cell_z_scores[idx] ?? 0))}
              style={{
                background: `color-mix(in oklab, var(--series-1) ${Math.round((freq / peak) ** 2 * 85)}%, var(--surface-2))`,
              }}
            >
              <span className="snowman-cell-coord">{cellCoord(idx)}</span>
              {fmt(freq * 100)}%
            </div>
          ))}
        </div>
      </div>

      <div className="stack">
        <div className="pda-panel stack">
          <div style={{ fontSize: 17, fontWeight: 600, lineHeight: 1.35 }}>{data.verdict}</div>
          <Switch
            checked={config.use_adaptive_prior}
            label={t('Учитывать в подсказках')}
            hint={t('Имеет смысл после сотен карт')}
            onChange={(v) => onUpdateConfig({ ...config, use_adaptive_prior: v })}
          />
        </div>

        <div className="pda-panel stack">
          {[
            { label: t('Углы'), value: data.zone_rates.corners },
            { label: t('Края'), value: data.zone_rates.edges },
            { label: t('Центр'), value: data.zone_rates.center },
          ].map((z) => (
            <div key={z.label}>
              <div className="row-between" style={{ marginBottom: 6 }}>
                <span className="muted">{z.label}</span>
                <b className="mono">{fmt(z.value * 100, 1)}%</b>
              </div>
              <div className="pda-bar-track">
                <div className="pda-bar-fill" style={{ width: `${Math.min(100, z.value * 400)}%` }} />
              </div>
            </div>
          ))}
        </div>

        {/* With fewer cards the backend cannot compare the two and sends placeholders. */}
        {data.sample_size >= 25 && (
          <div className="grid-2" style={{ gap: 12 }}>
            <Kpi label={t('Ходов без учёта')} value={fmt(data.kfold_uniform_ev, 2)} />
            <Kpi
              label={t('Ходов с учётом')}
              value={fmt(data.kfold_adaptive_ev, 2)}
              tone={data.kfold_adaptive_ev < data.kfold_uniform_ev ? 'ok' : undefined}
            />
          </div>
        )}
      </div>
    </div>
  );
}
