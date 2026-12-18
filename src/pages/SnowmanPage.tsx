import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Crosshair,
  Pause,
  Play,
  RotateCcw,
  ScanSearch,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { api, subscribeEvent } from '../lib/ipc';
import type { CellState, GameMode, SnowmanLiveState } from '../types/ipc';

const CELL_CYCLE: CellState[] = ['unknown', 'blue', 'green', 'yellow'];
const COL_LABELS = ['A', 'B', 'C', 'D', 'E', 'F'];

function cellCoord(idx: number): string {
  return `${COL_LABELS[idx % 6]}${Math.floor(idx / 6) + 1}`;
}

export function SnowmanPage() {
  const [live, setLive] = useState<SnowmanLiveState | null>(null);
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.snowmanGetLiveState().then(setLive);
    let unlisten: (() => void) | null = null;
    subscribeEvent<SnowmanLiveState>('snowman:state', (payload) => {
      setLive(payload);
    }).then((fn) => {
      unlisten = fn;
    });
    return () => {
      if (unlisten) unlisten();
    };
  }, []);

  if (!live) {
    return <div className="pda-panel">Загрузка состояния солвера...</div>;
  }

  const { solve } = live;
  const recRankMap = new Map<number, number>();
  solve.recommendations.forEach((r, idx) => recRankMap.set(r.cell, idx + 1));

  const cycleCell = async (idx: number, reverse = false) => {
    const nextBoard = [...live.board];
    const curPos = CELL_CYCLE.indexOf(nextBoard[idx]);
    const nextPos = reverse
      ? (curPos - 1 + CELL_CYCLE.length) % CELL_CYCLE.length
      : (curPos + 1) % CELL_CYCLE.length;
    nextBoard[idx] = CELL_CYCLE[nextPos];
    const nextSolve = await api.snowmanSolve(nextBoard);
    setLive((prev) => (prev ? { ...prev, board: nextBoard, solve: nextSolve } : prev));
  };

  const setMode = async (mode: GameMode) => {
    const next = await api.snowmanSetGameMode(mode);
    setLive(next);
  };

  const costPerClick = live.detected_mode === 'turbovik' ? 10 : 1;

  return (
    <div className="stack">
      {/* Top CV & Mode Toolbar */}
      <div className="pda-panel row-between" style={{ padding: '10px 14px' }}>
        <div className="row">
          <div className="pda-tabs">
            {(
              [
                { id: 'auto', label: 'Авто' },
                { id: 'snowman', label: 'Снеговик x1' },
                { id: 'turbovik', label: 'Турбовик x10' },
              ] as Array<{ id: GameMode; label: string }>
            ).map((tab) => (
              <button
                key={tab.id}
                className={`pda-tab ${live.game_mode === tab.id ? 'active' : ''}`}
                onClick={() => setMode(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <span
            className={`pda-tag ${
              live.cv_status === 'active'
                ? 'ok'
                : live.cv_status === 'conflict'
                  ? 'danger'
                  : live.cv_status === 'manual'
                    ? 'accent'
                    : 'gold'
            }`}
          >
            CV:{' '}
            {live.cv_status === 'active'
              ? `Активен (${live.cv_fps.toFixed(1)} FPS)`
              : live.cv_status === 'sleeping'
                ? 'Сон (0% CPU)'
                : live.cv_status === 'manual'
                  ? 'Безопасный ручной'
                  : live.cv_status === 'conflict'
                    ? 'Конфликт сетки'
                    : 'Нет калибровки'}
          </span>

          <span className={`pda-tag ${live.game_window_found ? 'ok' : ''}`}>
            STALZONE: {live.game_window_found ? 'Окно найдено' : 'Ожидание'}
          </span>
        </div>

        <div className="row">
          <button
            className={`pda-btn sm ${live.paused ? 'primary' : ''}`}
            onClick={async () => setLive(await api.snowmanSetPaused(!live.paused))}
          >
            {live.paused ? <Play size={13} strokeWidth={1.7} /> : <Pause size={13} strokeWidth={1.7} />}
            {live.paused ? 'Возобновить (F8)' : 'Пауза (F8)'}
          </button>
          <button
            className="pda-btn sm"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                const res = await api.snowmanTriggerAutodetect();
                setNotice(res.message);
              } finally {
                setBusy(false);
              }
            }}
          >
            <ScanSearch size={13} strokeWidth={1.6} />
            Автодетект
          </button>
          <button
            className="pda-btn sm"
            onClick={async () => {
              const res = await api.snowmanStartCalibrator();
              setNotice(res.message);
            }}
          >
            <Crosshair size={13} strokeWidth={1.6} />
            Калибровка (F9)
          </button>
          <button
            className="pda-btn sm danger"
            onClick={async () => {
              setLive(await api.snowmanResetBoard());
              setNotice('Доска 5x6 сброшена');
            }}
          >
            <RotateCcw size={13} strokeWidth={1.6} />
            Сброс (F6)
          </button>
        </div>
      </div>

      {notice && (
        <div className="pda-tag accent" style={{ padding: '6px 10px' }}>
          {notice}
        </div>
      )}

      {!solve.is_consistent && (
        <div className="pda-tag danger" style={{ padding: '8px 12px' }}>
          <AlertTriangle size={14} strokeWidth={1.7} />
          Несогласованное состояние доски — проверьте ошибочно отмеченную ячейку или нажмите Сброс (F6).
        </div>
      )}

      <div className="split-main-side">
        {/* Left: Interactive 5x6 Board */}
        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <div className="pda-panel-title">
              Поле лотереи 5x6
              <span className="pda-tag gold mono">
                {solve.yellows_found} / 4 жёлтых
              </span>
            </div>
            <label
              className="pda-switch"
              onClick={async () => setLive(await api.snowmanSetSafeMode(!live.safe_manual_mode))}
            >
              <span className={`pda-switch-track ${live.safe_manual_mode ? 'on' : ''}`}>
                <span className="pda-switch-thumb" />
              </span>
              <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>Ручной / Безопасный режим</span>
            </label>
          </div>

          <div className="snowman-board">
            {live.board.map((state, idx) => {
              const rank = recRankMap.get(idx);
              const prob = solve.cell_probs[idx] ?? 0;
              const pct = Math.round(prob * 100);
              const classes = [
                'snowman-cell',
                state !== 'unknown' ? `state-${state}` : '',
                rank === 1 ? 'rec-1' : rank === 2 ? 'rec-2' : rank === 3 ? 'rec-3' : '',
              ]
                .filter(Boolean)
                .join(' ');

              return (
                <button
                  key={idx}
                  className={classes}
                  onClick={() => cycleCell(idx, false)}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    cycleCell(idx, true);
                  }}
                  title={`Ячейка ${cellCoord(idx)} · ЛКМ: Закрыта -> Пусто -> Жёлт. грань -> Жёлтая (ПКМ: назад)`}
                >
                  <span className="snowman-cell-coord">{cellCoord(idx)}</span>
                  {rank && <span className={`snowman-cell-badge b${rank}`}>#{rank}</span>}
                  {state === 'unknown' ? (
                    <span
                      className="mono"
                      style={{
                        fontSize: 13,
                        fontWeight: rank === 1 ? 700 : 500,
                        color: rank === 1 ? 'var(--gold-bright)' : pct === 0 ? 'var(--text-dim)' : 'var(--text)',
                      }}
                    >
                      {pct}%
                    </span>
                  ) : (
                    <span
                      style={{
                        fontSize: 10.5,
                        fontWeight: 700,
                        letterSpacing: '0.05em',
                        color:
                          state === 'yellow'
                            ? '#fff8e6'
                            : state === 'green'
                              ? 'var(--gold-bright)'
                              : '#9ba5b8',
                      }}
                    >
                      {state === 'yellow' ? 'ЖЁЛТ' : state === 'green' ? 'ГРАНЬ' : 'ПУСТ'}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          <div className="row-between" style={{ fontSize: 11.5, color: 'var(--text-muted)', paddingTop: 4 }}>
            <span>ЛКМ: Закрыта -&gt; Пусто -&gt; Жёлт. грань -&gt; Жёлтая (ПКМ — назад)</span>
            <span className="mono">
              Метод: {solve.method} · {solve.solve_time_ms.toFixed(2)} мс
            </span>
          </div>
        </div>

        {/* Right: Top-3 Recommendations & Telemetry */}
        <div className="stack">
          <div className="pda-kpi-grid" style={{ gridTemplateColumns: 'repeat(2, 1fr)' }}>
            <div className="pda-kpi">
              <div className="pda-kpi-label">Ожидаемо ходов до конца</div>
              <div className="pda-kpi-value" style={{ color: 'var(--gold-bright)' }}>
                {solve.expected_remaining_clicks.toFixed(2)}
              </div>
              <div className="pda-kpi-sub mono">
                ~{Math.round(solve.expected_remaining_clicks * costPerClick)} углей ({live.detected_mode === 'turbovik' ? 'x10' : 'x1'})
              </div>
            </div>
            <div className="pda-kpi">
              <div className="pda-kpi-label">Совместимых раскладок</div>
              <div className="pda-kpi-value">{solve.hypotheses_count.toLocaleString('ru-RU')}</div>
              <div className="pda-kpi-sub mono">из 27 405 гипотез</div>
            </div>
          </div>

          <div className="pda-panel stack">
            <div className="pda-panel-header" style={{ marginBottom: 4 }}>
              <div className="pda-panel-title">
                <Sparkles size={14} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
                Топ-3 рекомендации солвера
              </div>
              <span className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                Кликов: {solve.clicks_made}
              </span>
            </div>

            {solve.is_complete ? (
              <div className="pda-tag ok" style={{ padding: '10px 12px' }}>
                <ShieldCheck size={15} strokeWidth={1.7} />
                Карточка закрыта (найдены все 4 жёлтых приза). Нажмите F6 для новой доски.
              </div>
            ) : (
              <div className="stack" style={{ gap: 8 }}>
                {solve.recommendations.slice(0, 3).map((rec, idx) => (
                  <div
                    key={rec.cell}
                    style={{
                      padding: '10px 12px',
                      borderRadius: 'var(--radius)',
                      background: idx === 0 ? 'var(--gold-dim)' : 'var(--bg)',
                      border: idx === 0 ? '1px solid var(--gold-border)' : '1px solid var(--border)',
                    }}
                  >
                    <div className="row-between">
                      <div className="row">
                        <span className={`pda-tag mono ${idx === 0 ? 'gold' : 'accent'}`}>#{idx + 1}</span>
                        <span className="mono" style={{ fontWeight: 700, fontSize: 14 }}>
                          {cellCoord(rec.cell)}
                        </span>
                        <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                          (ряд {rec.row + 1}, кол. {rec.col + 1})
                        </span>
                      </div>
                      <span className="mono" style={{ fontWeight: 700, color: idx === 0 ? 'var(--gold-bright)' : 'var(--text)' }}>
                        EV {rec.expected_clicks.toFixed(2)}
                      </span>
                    </div>
                    <div className="row" style={{ marginTop: 7, fontSize: 11.5, color: 'var(--text-muted)', gap: 12 }}>
                      <span className="mono" style={{ color: 'var(--gold-bright)' }}>
                        Жёлт: {(rec.p_yellow * 100).toFixed(1)}%
                      </span>
                      <span className="mono" style={{ color: '#d4a657' }}>
                        Жёлт. грань: {(rec.p_green * 100).toFixed(1)}%
                      </span>
                      <span className="mono" style={{ color: '#9ba5b8' }}>
                        Пусто: {(rec.p_blue * 100).toFixed(1)}%
                      </span>
                      <span className="mono" style={{ marginLeft: 'auto' }}>
                        IG {rec.info_gain.toFixed(2)} бит
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="pda-panel" style={{ fontSize: 11.5, color: 'var(--text-muted)', lineHeight: 1.55 }}>
            <div style={{ color: 'var(--text)', fontWeight: 600, marginBottom: 4 }}>Пассивный оверлей Win32</div>
            Оверлей защищён флагом <span className="mono">WDA_EXCLUDEFROMCAPTURE</span> (0x11), не перехватывает клики и не взаимодействует с памятью игры. Перерисовка происходит только при изменении состояния сетки.
          </div>
        </div>
      </div>
    </div>
  );
}
