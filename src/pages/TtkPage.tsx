import { useEffect, useState } from 'react';
import { Crosshair, Plus, Trash2 } from 'lucide-react';
import { api } from '../lib/ipc';
import type { ItemSummary, SavedBuild, TtkResult } from '../types/ipc';

interface WeaponSetup {
  id: string;
  weapon_id: string;
  weapon_upgrade: number;
  bullet_id: string;
  color: string;
}

const LINE_COLORS = ['#d99a2b', '#4d88c4', '#3ca374'];

export function TtkPage() {
  const [weapons, setWeapons] = useState<ItemSummary[]>([]);
  const [bullets, setBullets] = useState<ItemSummary[]>([]);
  const [builds, setBuilds] = useState<SavedBuild[]>([]);

  const [targetBr, setTargetBr] = useState(410);
  const [targetVit, setTargetVit] = useState(112);
  const [hitZone, setHitZone] = useState<'head' | 'body' | 'limbs'>('head');
  const [chartMode, setChartMode] = useState<'ttk' | 'damage'>('ttk');

  const [setups, setSetups] = useState<WeaponSetup[]>([
    { id: 's1', weapon_id: 'w_ak15', weapon_upgrade: 15, bullet_id: 'b_762_bp', color: LINE_COLORS[0] },
    { id: 's2', weapon_id: 'w_a545', weapon_upgrade: 15, bullet_id: 'b_545_sbp', color: LINE_COLORS[1] },
  ]);
  const [results, setResults] = useState<TtkResult[]>([]);

  useEffect(() => {
    Promise.all([
      api.dbSearchItems('', 'weapon', undefined, 120),
      api.dbSearchItems('', 'bullet', undefined, 80),
      api.listSavedBuilds(),
    ]).then(([w, b, sv]) => {
      setWeapons(w);
      setBullets(b);
      setBuilds(sv);
    });
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all(
      setups.map((s) =>
        api.calcTtk({
          weapon_id: s.weapon_id,
          weapon_upgrade: s.weapon_upgrade,
          bullet_id: s.bullet_id || null,
          target_bullet_res: targetBr,
          target_vitality: targetVit,
          target_hp: 100,
          hit_zone: hitZone,
          max_distance: 150,
        }),
      ),
    ).then((res) => {
      if (!cancelled) setResults(res);
    });
    return () => {
      cancelled = true;
    };
  }, [setups, targetBr, targetVit, hitZone]);

  const addSetup = () => {
    if (setups.length >= 3) return;
    const nextW = weapons[setups.length]?.id ?? 'w_vss_m';
    setSetups((prev) => [
      ...prev,
      {
        id: `s_${Date.now()}`,
        weapon_id: nextW,
        weapon_upgrade: 15,
        bullet_id: bullets[0]?.id ?? '',
        color: LINE_COLORS[prev.length % LINE_COLORS.length],
      },
    ]);
  };

  const maxY = Math.max(
    1,
    ...results.flatMap((r) => r.points.map((p) => (chartMode === 'ttk' ? p.ttk_ms : p.damage_per_shot))),
  );

  return (
    <div className="stack">
      {/* Target Settings */}
      <div className="pda-panel row-between">
        <div className="row" style={{ gap: 14 }}>
          <div>
            <label className="pda-label">Пресет цели (Сборка)</label>
            <select
              className="pda-select"
              onChange={(e) => {
                const b = builds.find((x) => x.id === e.target.value);
                if (b) {
                  setTargetBr(Math.round(b.summary_br ?? 350));
                  setTargetVit(112);
                }
              }}
            >
              <option value="">Вручную</option>
              {builds.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="pda-label">Пулестойкость цели</label>
            <input
              type="number"
              className="pda-input mono"
              style={{ width: 92 }}
              value={targetBr}
              onChange={(e) => setTargetBr(Math.max(0, Number(e.target.value)))}
            />
          </div>

          <div>
            <label className="pda-label">Живучесть %</label>
            <input
              type="number"
              className="pda-input mono"
              style={{ width: 84 }}
              value={targetVit}
              onChange={(e) => setTargetVit(Math.max(50, Number(e.target.value)))}
            />
          </div>

          <div>
            <label className="pda-label">Зона попадания</label>
            <div className="pda-tabs">
              {(
                [
                  { id: 'head', label: 'Голова' },
                  { id: 'body', label: 'Корпус' },
                  { id: 'limbs', label: 'Конечности' },
                ] as const
              ).map((z) => (
                <button
                  key={z.id}
                  className={`pda-tab ${hitZone === z.id ? 'active' : ''}`}
                  onClick={() => setHitZone(z.id)}
                >
                  {z.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        <button className="pda-btn accent" disabled={setups.length >= 3} onClick={addSetup}>
          <Plus size={14} strokeWidth={1.7} />
          Добавить ствол ({setups.length}/3)
        </button>
      </div>

      {/* Weapon Setups */}
      <div className="grid-3">
        {setups.map((s, idx) => (
          <div key={s.id} className="pda-panel stack" style={{ borderTop: `2px solid ${s.color}`, gap: 8 }}>
            <div className="row-between">
              <span className="pda-panel-title">
                <Crosshair size={13} strokeWidth={1.6} style={{ color: s.color }} />
                Сборка #{idx + 1}
              </span>
              {setups.length > 1 && (
                <button
                  className="pda-btn icon-only sm danger"
                  onClick={() => setSetups((prev) => prev.filter((x) => x.id !== s.id))}
                >
                  <Trash2 size={12} strokeWidth={1.6} />
                </button>
              )}
            </div>

            <select
              className="pda-select"
              value={s.weapon_id}
              onChange={(e) =>
                setSetups((prev) => prev.map((x) => (x.id === s.id ? { ...x, weapon_id: e.target.value } : x)))
              }
            >
              {weapons.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>

            <div className="row">
              <select
                className="pda-select"
                style={{ flex: 1 }}
                value={s.bullet_id}
                onChange={(e) =>
                  setSetups((prev) => prev.map((x) => (x.id === s.id ? { ...x, bullet_id: e.target.value } : x)))
                }
              >
                <option value="">Стандартный патрон</option>
                {bullets.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
              <input
                type="number"
                min={0}
                max={15}
                className="pda-input mono"
                style={{ width: 62 }}
                value={s.weapon_upgrade}
                onChange={(e) =>
                  setSetups((prev) =>
                    prev.map((x) =>
                      x.id === s.id ? { ...x, weapon_upgrade: Math.min(15, Math.max(0, Number(e.target.value))) } : x,
                    ),
                  )
                }
              />
            </div>

            {results[idx] && (
              <div className="row-between mono" style={{ fontSize: 11.5, color: 'var(--text-muted)', paddingTop: 4, borderTop: '1px solid var(--border)' }}>
                <span>10м: <strong style={{ color: 'var(--text)' }}>{results[idx].point_10m.ttk_ms} мс</strong> ({results[idx].point_10m.btk} пт.)</span>
                <span>35м: <strong style={{ color: 'var(--text)' }}>{results[idx].point_35m.ttk_ms} мс</strong></span>
              </div>
            )}
          </div>
        ))}
      </div>

      {/* SVG Distance Chart */}
      <div className="pda-panel stack">
        <div className="pda-panel-header" style={{ marginBottom: 4 }}>
          <span className="pda-panel-title">
            {chartMode === 'ttk' ? 'Время убийства TTK (мс) по дистанции 0–150 м' : 'Урон за выстрел по дистанции 0–150 м'}
          </span>
          <div className="pda-tabs">
            <button className={`pda-tab ${chartMode === 'ttk' ? 'active' : ''}`} onClick={() => setChartMode('ttk')}>
              TTK (мс)
            </button>
            <button className={`pda-tab ${chartMode === 'damage' ? 'active' : ''}`} onClick={() => setChartMode('damage')}>
              Урон / выстрел
            </button>
          </div>
        </div>

        <svg viewBox="0 0 760 225" style={{ width: '100%', height: 225 }}>
          {[0, 0.25, 0.5, 0.75, 1].map((t) => {
            const y = 192 - t * 164;
            const val = Math.round(maxY * t);
            return (
              <g key={t}>
                <line x1={46} y1={y} x2={744} y2={y} stroke="#242e40" strokeDasharray="3 3" />
                <text x={40} y={y + 3} textAnchor="end" fill="#5c697d" fontSize="10" fontFamily="monospace">
                  {val}
                </text>
              </g>
            );
          })}
          {[0, 25, 50, 75, 100, 125, 150].map((d) => {
            const x = 48 + (d / 150) * 692;
            return (
              <text key={d} x={x} y={212} textAnchor="middle" fill="#8592a6" fontSize="10" fontFamily="monospace">
                {d}м
              </text>
            );
          })}

          {results.map((r, idx) => (
            <polyline
              key={idx}
              fill="none"
              stroke={setups[idx]?.color ?? '#d99a2b'}
              strokeWidth="2.2"
              points={r.points
                .map((p) => {
                  const x = 48 + (p.distance / 150) * 692;
                  const v = chartMode === 'ttk' ? p.ttk_ms : p.damage_per_shot;
                  const y = 192 - (v / maxY) * 164;
                  return `${x.toFixed(1)},${y.toFixed(1)}`;
                })
                .join(' ')}
            />
          ))}
        </svg>
      </div>

      {/* Exact Stats Table */}
      <div className="pda-panel">
        <div className="pda-table-wrap">
          <table className="pda-table">
            <thead>
              <tr>
                <th>Оружие</th>
                <th>RPM / Магазин</th>
                <th>Перезарядка</th>
                <th>TTK 10м (BTK)</th>
                <th>TTK 35м (BTK)</th>
                <th>TTK 75м (BTK)</th>
                <th>DPS (10м)</th>
              </tr>
            </thead>
            <tbody>
              {results.map((r, idx) => (
                <tr key={idx}>
                  <td style={{ fontWeight: 600, color: setups[idx]?.color }}>{r.weapon_name}</td>
                  <td className="mono">{r.rate_of_fire} / {r.clip_size}</td>
                  <td className="mono">{r.reload_time.toFixed(2)} с</td>
                  <td className="mono">{r.point_10m.ttk_ms} мс ({r.point_10m.btk})</td>
                  <td className="mono">{r.point_35m.ttk_ms} мс ({r.point_35m.btk})</td>
                  <td className="mono">{r.point_75m.ttk_ms} мс ({r.point_75m.btk})</td>
                  <td className="mono" style={{ color: 'var(--gold-bright)', fontWeight: 700 }}>{r.point_10m.dps}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
