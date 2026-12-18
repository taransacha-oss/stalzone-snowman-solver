import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Crosshair,
  Eye,
  Flame,
  Gift,
  Hand,
  Pause,
  PartyPopper,
  Play,
  RotateCcw,
  ScanSearch,
  SquareDashed,
  X,
} from 'lucide-react';
import { ScreenReadingDialog } from '../components/ScreenReading';
import { attempt, fmt, MoreMenu, Tabs, toast } from '../components/ui';
import { api, subscribeEvent } from '../lib/ipc';
import { cellCoord } from '../lib/board';
import { t } from '../lib/i18n';
import type { CellState, GameMode, SnowmanLiveState } from '../types/ipc';

const CELL_CYCLE: CellState[] = ['unknown', 'blue', 'green', 'yellow'];
const CELL_TITLE: Record<CellState, string> = {
  unknown: t('Закрыта'),
  blue: t('Пусто'),
  green: t('Жёлтая рамка: приз рядом'),
  yellow: t('Жёлтый приз'),
};
const MODES: ReadonlyArray<{ id: GameMode; label: string }> = [
  { id: 'auto', label: t('Авто') },
  { id: 'snowman', label: t('Снеговик') },
  { id: 'turbovik', label: t('Турбовик') },
];

function statusOf(live: SnowmanLiveState): { tone: string; text: string } {
  if (live.paused) return { tone: 'gold', text: t('Пауза') };
  if (live.safe_manual_mode || live.cv_status === 'manual') return { tone: '', text: t('Ручной ввод') };
  if (live.cv_status === 'conflict') return { tone: 'danger', text: t('Поле прочитано с ошибкой') };
  if (!live.game_window_found) return { tone: '', text: t('Жду запуска игры') };
  if (live.cv_status === 'uncalibrated') return { tone: 'gold', text: t('Поле ещё не найдено') };
  if (live.cv_status === 'sleeping') return { tone: '', text: t('Жду окно игры') };
  return { tone: 'ok', text: t('Слежу за игрой') };
}

function CellMark({ state }: { state: CellState }) {
  if (state === 'yellow') return <Gift size={30} strokeWidth={1.9} />;
  if (state === 'green') return <SquareDashed size={26} strokeWidth={1.7} />;
  return <X size={22} strokeWidth={2} />;
}

export function SnowmanPage() {
  const [live, setLive] = useState<SnowmanLiveState | null>(null);
  const [askReading, setAskReading] = useState(false);

  useEffect(() => {
    api.snowmanGetLiveState().then(setLive);
    let unlisten: (() => void) | null = null;
    let disposed = false;
    subscribeEvent<SnowmanLiveState>('snowman:state', setLive).then((fn) => {
      if (disposed) fn();
      else unlisten = fn;
    });
    return () => {
      disposed = true;
      unlisten?.();
    };
  }, []);

  if (!live) return null;

  const { solve } = live;
  const status = statusOf(live);
  const needsField = !live.calibrated && !live.safe_manual_mode;
  const [best, ...others] = solve.is_complete ? [] : solve.recommendations.slice(0, 3);
  const rankOf = new Map(solve.recommendations.slice(0, 3).map((r, i) => [r.cell, i + 1]));
  const coalPerClick = live.detected_mode === 'turbovik' ? 10 : 1;

  const cycleCell = async (idx: number, step: 1 | -1) => {
    const board = [...live.board];
    board[idx] = CELL_CYCLE[(CELL_CYCLE.indexOf(board[idx]) + step + CELL_CYCLE.length) % CELL_CYCLE.length];
    const next = await attempt(() => api.snowmanSolve(board));
    if (next) setLive((prev) => prev && { ...prev, board, solve: next });
  };

  const findField = async () => {
    const res = await attempt(() => api.snowmanTriggerAutodetect());
    if (!res) return;
    toast(res.message, res.detected ? 'ok' : 'info');
    setLive(await api.snowmanGetLiveState());
  };
  const drawFrame = () => attempt(() => api.snowmanStartCalibrator());
  const update = async (work: () => Promise<SnowmanLiveState>) => {
    const next = await attempt(work);
    if (next) setLive(next);
  };

  return (
    <div className="stack">
      <div className="row-between">
        <Tabs value={live.game_mode} options={MODES} onChange={(m) => update(() => api.snowmanSetGameMode(m))} />
        <div className="row">
          <span className={`pda-tag ${status.tone}`}>
            <span className="dot" />
            {status.text}
          </span>
          {!live.safe_manual_mode && (
            <button className="pda-btn" title="F8" onClick={() => update(() => api.snowmanSetPaused(!live.paused))}>
              {live.paused ? <Play size={16} /> : <Pause size={16} />}
              {live.paused ? t('Продолжить') : t('Пауза')}
            </button>
          )}
          <button className="pda-btn" title="F6" onClick={() => update(() => api.snowmanResetBoard())}>
            <RotateCcw size={16} />
            {t('Новая карта')}
          </button>
          <MoreMenu
            actions={[
              ...(live.safe_manual_mode
                ? []
                : [
                    { label: t('Найти поле'), icon: ScanSearch, onClick: findField },
                    { label: t('Указать поле рамкой'), icon: Crosshair, kbd: 'F9', onClick: drawFrame },
                  ]),
              {
                label: live.safe_manual_mode ? t('Читать поле с экрана') : t('Ручной ввод'),
                icon: live.safe_manual_mode ? Eye : Hand,
                onClick: () =>
                  live.safe_manual_mode ? setAskReading(true) : update(() => api.snowmanSetSafeMode(true)),
              },
            ]}
          />
        </div>
      </div>

      {live.safe_manual_mode && solve.clicks_made === 0 && (
        <div className="notice">
          <Hand size={20} />
          <span className="grow">
            {t('Открой ячейку в игре и отметь её здесь: каждый клик меняет «пусто», «жёлтая рамка», «приз».')}
          </span>
          <button className="pda-btn ghost sm" onClick={() => setAskReading(true)}>
            {t('Читать с экрана')}
          </button>
        </div>
      )}

      {needsField && (
        <div className="notice">
          <ScanSearch size={20} />
          <span className="grow">{t('Открой Снеговика в игре, и поле найдётся само.')}</span>
          <button className="pda-btn primary sm" onClick={findField}>
            {t('Найти сейчас')}
          </button>
          <button className="pda-btn ghost sm" onClick={drawFrame}>
            {t('Указать рамкой')}
          </button>
        </div>
      )}

      {!solve.is_consistent && (
        <div className="notice danger">
          <AlertTriangle size={20} />
          {t('Такого поля не бывает. Проверь отмеченные ячейки или начни новую карту.')}
        </div>
      )}

      <div className="snowman-layout">
        <div className="pda-panel">
          <div className="snowman-board">
            {live.board.map((state, idx) => {
              const rank = rankOf.get(idx);
              const pct = Math.round((solve.cell_probs[idx] ?? 0) * 100);
              const cls =
                state !== 'unknown' ? `state-${state}` : rank ? `rec-${rank}` : pct === 0 ? 'zero' : '';
              return (
                <button
                  key={idx}
                  className={`snowman-cell ${cls}`}
                  title={`${cellCoord(idx)} · ${CELL_TITLE[state]}`}
                  onClick={() => cycleCell(idx, 1)}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    cycleCell(idx, -1);
                  }}
                >
                  <span className="snowman-cell-coord">{cellCoord(idx)}</span>
                  {state === 'unknown' ? `${pct}%` : <CellMark state={state} />}
                </button>
              );
            })}
          </div>
        </div>

        <div className="stack">
          <div className="pda-panel stack">
            {best ? (
              <>
                <div className="next-move">
                  <div className="next-move-cell">{cellCoord(best.cell)}</div>
                  <div>
                    <div className="muted">{t('Открой следующей')}</div>
                    <div style={{ fontSize: 27, fontWeight: 650, letterSpacing: '-0.02em' }}>
                      {fmt(best.p_yellow * 100)}% <span className="muted" style={{ fontSize: 16 }}>{t('на приз')}</span>
                    </div>
                  </div>
                </div>
                {others.length > 0 && (
                  <div className="grid-2" style={{ gap: 8 }}>
                    {others.map((r) => (
                      <div key={r.cell} className="tile">
                        <b style={{ fontSize: 19 }}>{cellCoord(r.cell)}</b>
                        <span className="muted mono">{fmt(r.p_yellow * 100)}%</span>
                      </div>
                    ))}
                  </div>
                )}
              </>
            ) : (
              <div className="next-move">
                <div className="next-move-cell" style={{ background: 'var(--ok)' }}>
                  <PartyPopper size={40} strokeWidth={1.8} />
                </div>
                <div>
                  <div style={{ fontSize: 19, fontWeight: 650 }}>{t('Все призы найдены')}</div>
                  <div className="muted">
                    {live.safe_manual_mode
                      ? t('Нажми «Новая карта», и эта попадёт в статистику')
                      : t('Открыто ячеек: {0}', solve.clicks_made)}
                  </div>
                </div>
              </div>
            )}
          </div>

          <div className="grid-2" style={{ gap: 12 }}>
            <div className="pda-kpi">
              <div className="pda-kpi-label">{t('Найдено призов')}</div>
              <div className="pda-kpi-value row" style={{ gap: 5, marginTop: 8 }}>
                {[0, 1, 2, 3].map((i) => (
                  <Gift
                    key={i}
                    size={25}
                    strokeWidth={1.9}
                    color={i < solve.yellows_found ? 'var(--gold)' : 'var(--surface-3)'}
                  />
                ))}
              </div>
            </div>
            <div className="pda-kpi">
              <div className="pda-kpi-label">{t('Ещё угля')}</div>
              <div className="pda-kpi-value row" style={{ gap: 6 }}>
                <Flame size={22} color="var(--accent)" />
                {fmt(solve.expected_remaining_clicks * coalPerClick)}
              </div>
            </div>
          </div>
        </div>
      </div>
      {askReading && (
        <ScreenReadingDialog
          onConfirm={() => update(() => api.snowmanSetSafeMode(false))}
          onClose={() => setAskReading(false)}
        />
      )}
    </div>
  );
}
