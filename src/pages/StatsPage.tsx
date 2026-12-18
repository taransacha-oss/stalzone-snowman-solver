import { useEffect, useState } from 'react';
import { Download, Eye, Trash2, X } from 'lucide-react';
import { api } from '../lib/ipc';
import type { CardRecord, StatsResponse } from '../types/ipc';

const COL_LABELS = ['A', 'B', 'C', 'D', 'E', 'F'];
const cellCoord = (idx: number) => `${COL_LABELS[idx % 6]}${Math.floor(idx / 6) + 1}`;

export function StatsPage() {
  const [modeFilter, setModeFilter] = useState<'all' | 'snowman' | 'turbovik'>('all');
  const [stats, setStats] = useState<StatsResponse | null>(null);
  const [replayCard, setReplayCard] = useState<CardRecord | null>(null);
  const [replayStep, setReplayStep] = useState(0);
  const [notice, setNotice] = useState('');

  const load = async (filter: string) => {
    const res = await api.snowmanGetStats(filter);
    setStats(res);
  };

  useEffect(() => {
    load(modeFilter);
  }, [modeFilter]);

  if (!stats) return <div className="pda-panel">Загрузка статистики...</div>;

  const { summary, detailed, history } = stats;
  const histEntries = Object.entries(detailed.clicks_histogram)
    .map(([k, v]) => ({ clicks: Number(k), count: v }))
    .sort((a, b) => a.clicks - b.clicks);
  const maxHist = Math.max(1, ...histEntries.map((h) => h.count));

  const exportCsv = async () => {
    const csv = await api.snowmanExportStatsCsv();
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'stalzone_snowman_stats.csv';
    a.click();
    URL.revokeObjectURL(url);
    setNotice('CSV экспортирован');
  };

  return (
    <div className="stack">
      <div className="row-between">
        <div className="pda-tabs">
          {(
            [
              { id: 'all', label: 'Все режимы' },
              { id: 'snowman', label: 'Снеговик x1' },
              { id: 'turbovik', label: 'Турбовик x10' },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              className={`pda-tab ${modeFilter === t.id ? 'active' : ''}`}
              onClick={() => setModeFilter(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="row">
          {notice && <span className="pda-tag ok">{notice}</span>}
          <button className="pda-btn sm" onClick={exportCsv}>
            <Download size={13} strokeWidth={1.6} />
            Экспорт CSV
          </button>
          <button
            className="pda-btn sm danger"
            onClick={async () => {
              await api.snowmanClearStats();
              await load(modeFilter);
              setNotice('Статистика очищена');
            }}
          >
            <Trash2 size={13} strokeWidth={1.6} />
            Очистить
          </button>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="pda-kpi-grid">
        <div className="pda-kpi">
          <div className="pda-kpi-label">Закрыто карточек</div>
          <div className="pda-kpi-value">{summary.total_cards}</div>
          <div className="pda-kpi-sub mono">
            x1: {summary.snowman_cards} · x10: {summary.turbovik_cards}
          </div>
        </div>
        <div className="pda-kpi">
          <div className="pda-kpi-label">Среднее кликов</div>
          <div className="pda-kpi-value" style={{ color: 'var(--gold-bright)' }}>
            {summary.avg_clicks_per_card.toFixed(2)}
          </div>
          <div className="pda-kpi-sub mono">
            Мин {summary.best_card_clicks} · Макс {summary.worst_card_clicks}
          </div>
        </div>
        <div className="pda-kpi">
          <div className="pda-kpi-label">Сэкономлено угля</div>
          <div className="pda-kpi-value" style={{ color: 'var(--ok)' }}>
            +{Math.round(summary.coals_saved_vs_random).toLocaleString('ru-RU')}
          </div>
          <div className="pda-kpi-sub mono">
            vs Ромб: +{Math.round(summary.coals_saved_vs_diamond)}
          </div>
        </div>
        <div className="pda-kpi">
          <div className="pda-kpi-label">Индекс удачи</div>
          <div className="pda-kpi-value">{detailed.luck_index >= 0 ? `+${detailed.luck_index.toFixed(2)}` : detailed.luck_index.toFixed(2)}</div>
          <div className="pda-kpi-sub mono">Точность #1: {detailed.follow_rate.toFixed(1)}%</div>
        </div>
        <div className="pda-kpi">
          <div className="pda-kpi-label">Серия &lt;= 11 кликов</div>
          <div className="pda-kpi-value">
            {detailed.current_streak_le11} / {detailed.best_streak_le11}
          </div>
          <div className="pda-kpi-sub mono">Темп: {Math.round(detailed.cards_per_hour)} карт/ч</div>
        </div>
      </div>

      {/* Charts */}
      <div className="grid-2">
        <div className="pda-panel">
          <div className="pda-panel-header">
            <span className="pda-panel-title">Распределение кликов по карточкам</span>
            <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
              Оптимум: 11.35
            </span>
          </div>
          <svg viewBox="0 0 420 155" style={{ width: '100%', height: 155 }}>
            {histEntries.map((item, idx) => {
              const barW = Math.max(14, Math.floor(380 / Math.max(1, histEntries.length)) - 6);
              const x = 22 + idx * (barW + 6);
              const h = Math.max(4, Math.round((item.count / maxHist) * 105));
              const y = 128 - h;
              const isGood = item.clicks <= 11;
              return (
                <g key={item.clicks}>
                  <rect
                    x={x}
                    y={y}
                    width={barW}
                    height={h}
                    rx={2}
                    fill={isGood ? '#4d88c4' : '#36445c'}
                  />
                  <text x={x + barW / 2} y={y - 4} textAnchor="middle" fill="#8592a6" fontSize="9.5" fontFamily="monospace">
                    {item.count}
                  </text>
                  <text x={x + barW / 2} y={145} textAnchor="middle" fill="#8592a6" fontSize="10" fontFamily="monospace">
                    {item.clicks}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>

        <div className="pda-panel">
          <div className="pda-panel-header">
            <span className="pda-panel-title">Скользящее среднее (Rolling-10)</span>
            <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
              Последние {detailed.rolling_avg.length} игр
            </span>
          </div>
          <svg viewBox="0 0 420 155" style={{ width: '100%', height: 155 }}>
            {[8, 11, 14].map((v) => {
              const y = 130 - ((v - 6) / 11) * 105;
              return (
                <g key={v}>
                  <line x1={28} y1={y} x2={406} y2={y} stroke="#242e40" strokeDasharray="3 3" />
                  <text x={4} y={y + 3} fill="#5c697d" fontSize="9.5" fontFamily="monospace">
                    {v}
                  </text>
                </g>
              );
            })}
            {detailed.rolling_avg.length > 1 && (
              <polyline
                fill="none"
                stroke="#d99a2b"
                strokeWidth="2"
                points={detailed.rolling_avg
                  .map((v, idx) => {
                    const x = 30 + (idx / Math.max(1, detailed.rolling_avg.length - 1)) * 374;
                    const y = 130 - ((Math.min(17, Math.max(6, v)) - 6) / 11) * 105;
                    return `${x.toFixed(1)},${y.toFixed(1)}`;
                  })
                  .join(' ')}
              />
            )}
          </svg>
        </div>
      </div>

      {/* History Table */}
      <div className="pda-panel">
        <div className="pda-panel-header">
          <span className="pda-panel-title">История карточек (нажмите для пошагового реплея)</span>
          <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
            Потрачено угля: {summary.total_coals_spent.toLocaleString('ru-RU')}
          </span>
        </div>
        <div className="pda-table-wrap">
          <table className="pda-table">
            <thead>
              <tr>
                <th>Время</th>
                <th>Режим</th>
                <th>Кликов</th>
                <th>Уголь</th>
                <th>Длительность</th>
                <th>Источник</th>
                <th style={{ textAlign: 'right' }}>Реплей</th>
              </tr>
            </thead>
            <tbody>
              {history.map((row, idx) => (
                <tr
                  key={`${row.timestamp}_${idx}`}
                  className="clickable"
                  onClick={() => {
                    setReplayCard(row);
                    setReplayStep(row.move_history?.length ?? 0);
                  }}
                >
                  <td className="mono">{row.timestamp}</td>
                  <td>
                    <span className={`pda-tag ${row.mode === 'turbovik' ? 'gold' : 'accent'}`}>
                      {row.mode === 'turbovik' ? 'Турбовик x10' : 'Снеговик x1'}
                    </span>
                  </td>
                  <td className="mono" style={{ fontWeight: 700, color: row.clicks_used <= 11 ? 'var(--ok)' : 'var(--text)' }}>
                    {row.clicks_used}
                  </td>
                  <td className="mono">{row.coals_spent}</td>
                  <td className="mono">{row.duration_sec.toFixed(1)} с</td>
                  <td>{row.source === 'live' ? 'CV Live' : 'Ручной'}</td>
                  <td style={{ textAlign: 'right' }}>
                    <button className="pda-btn sm">
                      <Eye size={12} strokeWidth={1.6} />
                      Разбор
                    </button>
                  </td>
                </tr>
              ))}
              {history.length === 0 && (
                <tr>
                  <td colSpan={7} style={{ textAlign: 'center', color: 'var(--text-muted)', padding: 20 }}>
                    Завершённых карточек пока нет
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Board Replay Modal */}
      {replayCard && (
        <div
          className="pda-modal-backdrop"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) setReplayCard(null);
          }}
        >
          <div className="pda-modal" style={{ maxWidth: 560 }}>
            <div className="pda-modal-header">
              <div className="row">
                <span style={{ fontWeight: 600 }}>Пошаговый реплей доски</span>
                <span className="pda-tag gold mono">{replayCard.clicks_used} кликов</span>
              </div>
              <button className="pda-btn icon-only sm" onClick={() => setReplayCard(null)}>
                <X size={14} strokeWidth={1.6} />
              </button>
            </div>
            <div className="pda-modal-body stack">
              <div className="snowman-board" style={{ maxWidth: 380, margin: '0 auto' }}>
                {Array.from({ length: 30 }, (_, idx) => {
                  const moves = (replayCard.move_history ?? []).slice(0, replayStep);
                  const mv = moves.find((m) => m.cell === idx);
                  const isKnownYellow = replayCard.yellow_cells?.includes(idx);
                  const st = mv ? mv.result : isKnownYellow && !replayCard.move_history ? 'yellow' : 'unknown';
                  return (
                    <div
                      key={idx}
                      className={`snowman-cell ${st !== 'unknown' ? `state-${st}` : ''}`}
                      style={{ cursor: 'default' }}
                    >
                      <span className="snowman-cell-coord">{cellCoord(idx)}</span>
                      {mv && <span className="mono" style={{ fontSize: 11, fontWeight: 700 }}>#{mv.step}</span>}
                    </div>
                  );
                })}
              </div>

              {replayCard.move_history && replayCard.move_history.length > 0 ? (
                <div className="stack" style={{ gap: 6 }}>
                  <div className="row-between">
                    <span className="mono" style={{ fontSize: 12 }}>
                      Шаг {replayStep} из {replayCard.move_history.length}
                    </span>
                    <div className="row">
                      <button className="pda-btn sm" disabled={replayStep <= 0} onClick={() => setReplayStep((s) => Math.max(0, s - 1))}>
                        Назад
                      </button>
                      <button
                        className="pda-btn sm primary"
                        disabled={replayStep >= replayCard.move_history.length}
                        onClick={() => setReplayStep((s) => Math.min(replayCard.move_history!.length, s + 1))}
                      >
                        Вперёд
                      </button>
                    </div>
                  </div>
                </div>
              ) : (
                <div style={{ fontSize: 12, color: 'var(--text-muted)', textAlign: 'center' }}>
                  Показаны финальные позиции 4 жёлтых ячеек для карточки от {replayCard.timestamp}.
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
