import { useCallback, useEffect, useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight, Download, Flame, Gift, Snowflake, SquareDashed, Trash2, X, type LucideIcon } from 'lucide-react';
import { BarChart, LineChart } from '../components/Charts';
import { attempt, ConfirmButton, Empty, fmt, Kpi, Modal, plural, signed, Tabs, toast } from '../components/ui';
import { api } from '../lib/ipc';
import { cellCoord } from '../lib/board';
import { saveFile } from '../lib/files';
import { t } from '../lib/i18n';
import type { CardRecord, DropStats, StatsResponse } from '../types/ipc';

type ModeFilter = 'all' | 'snowman' | 'turbovik';
const FILTERS = [
  { id: 'all', label: t('Все') },
  { id: 'snowman', label: t('Снеговик') },
  { id: 'turbovik', label: t('Турбовик') },
] as const;

const DROPS: ReadonlyArray<{ key: 'yellow' | 'green' | 'blue'; label: string; icon: LucideIcon; color: string }> = [
  { key: 'yellow', label: t('Жёлтые призы'), icon: Gift, color: 'var(--gold)' },
  { key: 'green', label: t('С жёлтой рамкой'), icon: SquareDashed, color: 'var(--gold)' },
  { key: 'blue', label: t('Остальные'), icon: X, color: 'var(--text-dim)' },
];

/** Every opened cell of the event gives a reward. */
function Drops({ drops }: { drops: DropStats }) {
  return (
    <div className="pda-panel row" style={{ gap: '18px 34px' }}>
      <div>
        <div className="pda-kpi-label">{t('Всего выпало наград')}</div>
        <div style={{ fontSize: 40, fontWeight: 700, lineHeight: 1.1, letterSpacing: '-0.03em', color: 'var(--accent)' }}>
          {fmt(drops.total)}
        </div>
      </div>
      <div className="row grow" style={{ gap: '14px 30px', justifyContent: 'flex-end' }}>
        {DROPS.map(({ key, label, icon: Icon, color }) => (
          <div key={key} className="row nowrap" style={{ gap: 12 }}>
            <Icon size={26} strokeWidth={1.8} color={color} />
            <div>
              <b style={{ fontSize: 20 }}>{fmt(drops[key])}</b>
              <div className="small dim">{label}</div>
            </div>
          </div>
        ))}
      </div>
      {drops.unknown > 0 && (
        <div className="small dim" style={{ flexBasis: '100%' }}>
          {t('Ещё {0} без разбивки: на старых картах ходы не записывались.', fmt(drops.unknown))}
        </div>
      )}
    </div>
  );
}

function Replay({ card, onClose }: { card: CardRecord; onClose: () => void }) {
  const moves = card.move_history ?? [];
  const [step, setStep] = useState(moves.length);
  const opened = new Map(moves.slice(0, step).map((m) => [m.cell, m]));

  return (
    <Modal title={t('Карта за {0}', plural(card.clicks_used, 'ход', 'хода', 'ходов'))} width={520} onClose={onClose}>
      <div className="stack">
        <div className="snowman-board">
          {Array.from({ length: 30 }, (_, idx) => {
            const move = opened.get(idx);
            const state = move?.result ?? (moves.length === 0 && card.yellow_cells?.includes(idx) ? 'yellow' : 'unknown');
            return (
              <div key={idx} className={`snowman-cell ${state !== 'unknown' ? `state-${state}` : 'zero'}`}>
                <span className="snowman-cell-coord">{move ? move.step : cellCoord(idx)}</span>
                {state === 'yellow' && <Gift size={24} />}
                {state === 'green' && <SquareDashed size={22} />}
                {state === 'blue' && <X size={18} />}
              </div>
            );
          })}
        </div>
        {moves.length > 0 ? (
          <div className="row-between">
            <button className="pda-btn" disabled={step === 0} onClick={() => setStep(step - 1)}>
              <ChevronLeft size={17} />
              {t('Назад')}
            </button>
            <span className="mono muted">
              {t('{0} из {1}', step, moves.length)}
            </span>
            <button className="pda-btn" disabled={step === moves.length} onClick={() => setStep(step + 1)}>
              {t('Вперёд')}
              <ChevronRight size={17} />
            </button>
          </div>
        ) : (
          <div className="small dim">{t('Ходы этой карты не записаны, видны только призы.')}</div>
        )}
      </div>
    </Modal>
  );
}

export function StatsPage() {
  const [mode, setMode] = useState<ModeFilter>('all');
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [replay, setReplay] = useState<CardRecord | null>(null);

  const load = useCallback(async () => {
    const res = await attempt(() => api.snowmanGetStats(mode));
    if (res) setStats(res);
  }, [mode]);

  useEffect(() => {
    load();
  }, [load]);

  const bars = useMemo(
    () =>
      Object.entries(stats?.detailed.clicks_histogram ?? {})
        .map(([clicks, count]) => ({ label: clicks, value: count, strong: Number(clicks) <= 11 }))
        .sort((a, b) => Number(a.label) - Number(b.label)),
    [stats],
  );

  if (!stats) return null;
  const { summary, detailed, history } = stats;
  const rolling = detailed.rolling_avg.map((y, i) => ({ x: i + 1, y }));

  const exportCsv = async () => {
    const csv = await attempt(() => api.snowmanExportStatsCsv());
    // The BOM makes Excel read the Cyrillic text correctly.
    if (csv !== undefined) saveFile('skhron_snowman.csv', `\uFEFF${csv}`, 'text/csv');
  };

  return (
    <div className="stack">
      <div className="row-between">
        <Tabs<ModeFilter> value={mode} options={FILTERS} onChange={setMode} />
        {history.length > 0 && (
          <div className="row">
            <button className="pda-btn ghost" onClick={exportCsv}>
              <Download size={16} />
              CSV
            </button>
            <ConfirmButton
              label={t('Очистить')}
              confirmLabel={t('Стереть всё?')}
              icon={Trash2}
              onConfirm={async () => {
                await attempt(() => api.snowmanClearStats());
                await load();
                toast(t('Статистика очищена'));
              }}
            />
          </div>
        )}
      </div>

      {history.length === 0 ? (
        <div className="pda-panel">
          <Empty icon={Snowflake}>{t('Закрой первую карту снеговика, и здесь появится статистика. Отмечаешь ячейки сам? Карта сохранится, когда нажмёшь «Новая карта».')}</Empty>
        </div>
      ) : (
        <>
          <Drops drops={stats.drops} />
          <div className="pda-kpi-grid">
            <Kpi label={t('Карт закрыто')} value={fmt(summary.total_cards)} sub={t('{0} угля', fmt(summary.total_coals_spent))} />
            <Kpi
              label={t('Ходов на карту')}
              value={fmt(summary.avg_clicks_per_card, 1)}
              tone="accent"
              sub={t('от {0} до {1}', summary.best_card_clicks, summary.worst_card_clicks)}
            />
            <Kpi
              label={t('Сэкономлено угля')}
              value={fmt(Math.max(0, summary.coals_saved_vs_random))}
              tone="ok"
              sub={t('против случайных ходов')}
            />
            <Kpi label={t('Удача')} value={signed(detailed.luck_index, 2)} sub={t('по подсказке {0}%', fmt(detailed.follow_rate))} />
            <Kpi
              label={t('Серия до 11 ходов')}
              value={detailed.current_streak_le11}
              sub={t('лучшая {0}', detailed.best_streak_le11)}
            />
          </div>

          <div className="grid-2">
            <div className="pda-panel">
              <div className="pda-panel-header">
                <span className="pda-panel-title">{t('Ходов на карту')}</span>
              </div>
              <BarChart
                ariaLabel={t('Сколько карт закрыто за каждое число ходов')}
                bars={bars}
                tip={(b) => `${plural(Number(b.label), 'ход', 'хода', 'ходов')}: ${plural(b.value, 'карта', 'карты', 'карт')}`}
              />
            </div>
            <div className="pda-panel">
              <div className="pda-panel-header">
                <span className="pda-panel-title">{t('Среднее за 10 карт')}</span>
              </div>
              <LineChart
                ariaLabel={t('Среднее число ходов за последние десять карт')}
                height={200}
                yMin={6}
                yMax={16}
                series={[{ name: t('ходов'), color: 'var(--series-1)', points: rolling }]}
                xTicks={rolling.length > 1 ? [1, rolling.length] : []}
                formatX={(x) => t('карта {0}', x)}
                formatY={(y) => fmt(y, Number.isInteger(y) ? 0 : 1)}
              />
            </div>
          </div>

          <div className="pda-panel">
            <div className="pda-panel-header">
              <span className="pda-panel-title">{t('История')}</span>
            </div>
            <div className="pda-table-wrap">
              <table className="pda-table">
                <thead>
                  <tr>
                    <th>{t('Когда')}</th>
                    <th>{t('Режим')}</th>
                    <th>{t('Ходов')}</th>
                    <th>{t('Уголь')}</th>
                    <th style={{ textAlign: 'right' }}>{t('Время')}</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((row, idx) => (
                    <tr
                      key={`${row.timestamp}_${idx}`}
                      className="clickable"
                      title={t('Посмотреть по ходам')}
                      onClick={() => setReplay(row)}
                    >
                      <td>{row.timestamp}</td>
                      <td>{row.mode === 'turbovik' ? t('Турбовик') : t('Снеговик')}</td>
                      <td style={{ fontWeight: 650, color: row.clicks_used <= 11 ? 'var(--ok)' : undefined }}>
                        {row.clicks_used}
                      </td>
                      <td>
                        <span className="row nowrap" style={{ gap: 5 }}>
                          <Flame size={14} color="var(--accent)" />
                          {row.coals_spent}
                        </span>
                      </td>
                      <td style={{ textAlign: 'right' }}>{row.duration_sec > 0 ? t('{0} с', fmt(row.duration_sec)) : '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}

      {replay && <Replay card={replay} onClose={() => setReplay(null)} />}
    </div>
  );
}
