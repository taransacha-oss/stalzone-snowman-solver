import { useEffect, useState } from 'react';
import { AlertTriangle, Columns, Plus, Save, Shield, Trash2 } from 'lucide-react';
import { api } from '../lib/ipc';
import type { ArtifactSlotInput, BuildCalcResult, BuildInput, ItemSummary, SavedBuild } from '../types/ipc';

export function BuildsPage() {
  const [tab, setTab] = useState<'editor' | 'compare'>('editor');
  const [armors, setArmors] = useState<ItemSummary[]>([]);
  const [containers, setContainers] = useState<ItemSummary[]>([]);
  const [artefacts, setArtefacts] = useState<ItemSummary[]>([]);
  const [saved, setSaved] = useState<SavedBuild[]>([]);

  const [buildName, setBuildName] = useState('Центурион · ПВП Жир');
  const [input, setInput] = useState<BuildInput>({
    armor_id: 'a_centurion',
    armor_upgrade: 15,
    container_id: 'c_berloga6',
    artifacts: [
      { item_id: 'art_atom', quality_pct: 128, upgrade: 15 },
      { item_id: 'art_prism', quality_pct: 132, upgrade: 15 },
      { item_id: 'art_prism', quality_pct: 124, upgrade: 15 },
      { item_id: 'art_shard', quality_pct: 130, upgrade: 15 },
      { item_id: 'art_shard', quality_pct: 125, upgrade: 15 },
      { item_id: 'art_sun', quality_pct: 122, upgrade: 15 },
    ],
  });
  const [result, setResult] = useState<BuildCalcResult | null>(null);
  const [notice, setNotice] = useState('');

  // Side-by-side compare state
  const [cmpA, setCmpA] = useState<string>('');
  const [cmpB, setCmpB] = useState<string>('');
  const [resA, setResA] = useState<BuildCalcResult | null>(null);
  const [resB, setResB] = useState<BuildCalcResult | null>(null);

  useEffect(() => {
    Promise.all([
      api.dbSearchItems('', 'armor', undefined, 80),
      api.dbSearchItems('', 'containers', undefined, 40),
      api.dbSearchItems('', 'artefact', undefined, 150),
      api.listSavedBuilds(),
    ]).then(([arm, cnt, art, sv]) => {
      setArmors(arm);
      setContainers(cnt);
      setArtefacts(art);
      setSaved(sv);
      if (sv.length > 0) setCmpA(sv[0].id);
      if (sv.length > 1) setCmpB(sv[1].id);
    });
  }, []);

  useEffect(() => {
    api.calcBuild(input).then(setResult);
  }, [input]);

  useEffect(() => {
    const ba = saved.find((b) => b.id === cmpA);
    const bb = saved.find((b) => b.id === cmpB);
    if (ba) api.calcBuild(ba.input).then(setResA);
    if (bb) api.calcBuild(bb.input).then(setResB);
  }, [cmpA, cmpB, saved]);

  const updateSlot = (idx: number, patch: Partial<ArtifactSlotInput>) => {
    setInput((prev) => ({
      ...prev,
      artifacts: prev.artifacts.map((a, i) => (i === idx ? { ...a, ...patch } : a)),
    }));
  };

  const addSlot = () => {
    const maxSlots = result?.container_slots ?? 6;
    if (input.artifacts.length >= maxSlots) return;
    const firstArt = artefacts[0]?.id ?? 'art_prism';
    setInput((prev) => ({
      ...prev,
      artifacts: [...prev.artifacts, { item_id: firstArt, quality_pct: 120, upgrade: 15 }],
    }));
  };

  const removeSlot = (idx: number) => {
    setInput((prev) => ({
      ...prev,
      artifacts: prev.artifacts.filter((_, i) => i !== idx),
    }));
  };

  const handleSave = async () => {
    const item = await api.saveBuild(buildName, input);
    setSaved((prev) => [item, ...prev]);
    setNotice(`Сборка «${item.name}» сохранена`);
  };

  return (
    <div className="stack">
      <div className="row-between">
        <div className="pda-tabs">
          <button className={`pda-tab ${tab === 'editor' ? 'active' : ''}`} onClick={() => setTab('editor')}>
            Конструктор сборки
          </button>
          <button className={`pda-tab ${tab === 'compare' ? 'active' : ''}`} onClick={() => setTab('compare')}>
            <Columns size={13} strokeWidth={1.6} style={{ marginRight: 5, verticalAlign: -2 }} />
            Сравнение сборок ({saved.length})
          </button>
        </div>

        <div className="row">
          {notice && <span className="pda-tag ok">{notice}</span>}
          <input
            className="pda-input"
            style={{ width: 210 }}
            value={buildName}
            onChange={(e) => setBuildName(e.target.value)}
            placeholder="Название сборки..."
          />
          <button className="pda-btn primary" onClick={handleSave}>
            <Save size={13} strokeWidth={1.7} />
            Сохранить
          </button>
        </div>
      </div>

      {tab === 'editor' ? (
        <div className="split-main-side">
          {/* Left: Gear & Artifact Slots */}
          <div className="stack">
            <div className="pda-panel stack">
              <div className="pda-panel-header" style={{ marginBottom: 4 }}>
                <span className="pda-panel-title">
                  <Shield size={14} strokeWidth={1.6} style={{ color: 'var(--accent)' }} />
                  Броня и Контейнер
                </span>
                {result && (
                  <span className="pda-tag accent mono">
                    {result.container_slots} слот. · эфф. {result.container_effectiveness}% · защ. {result.container_inner_protection}%
                  </span>
                )}
              </div>

              <div className="grid-2">
                <div>
                  <label className="pda-label">Бронекостюм</label>
                  <select
                    className="pda-select"
                    style={{ width: '100%' }}
                    value={input.armor_id ?? ''}
                    onChange={(e) => setInput({ ...input, armor_id: e.target.value || null })}
                  >
                    <option value="">Без брони</option>
                    {armors.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="pda-label">Заточка брони: +{input.armor_upgrade}</label>
                  <input
                    type="range"
                    min={0}
                    max={15}
                    value={input.armor_upgrade}
                    onChange={(e) => setInput({ ...input, armor_upgrade: Number(e.target.value) })}
                    style={{ width: '100%', accentColor: 'var(--gold)' }}
                  />
                </div>
              </div>

              <div>
                <label className="pda-label">Контейнер</label>
                <select
                  className="pda-select"
                  style={{ width: '100%' }}
                  value={input.container_id ?? ''}
                  onChange={(e) => setInput({ ...input, container_id: e.target.value || null })}
                >
                  <option value="">Без контейнера</option>
                  {containers.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.primary_metric})
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="pda-panel stack">
              <div className="pda-panel-header" style={{ marginBottom: 4 }}>
                <span className="pda-panel-title">
                  Артефакты ({input.artifacts.length} / {result?.container_slots ?? 6})
                </span>
                <button
                  className="pda-btn sm accent"
                  disabled={input.artifacts.length >= (result?.container_slots ?? 6)}
                  onClick={addSlot}
                >
                  <Plus size={13} strokeWidth={1.7} />
                  Добавить слот
                </button>
              </div>

              <div className="stack" style={{ gap: 7 }}>
                {input.artifacts.map((slot, idx) => (
                  <div
                    key={idx}
                    className="row"
                    style={{
                      padding: '8px 10px',
                      background: 'var(--bg)',
                      border: '1px solid var(--border)',
                      borderRadius: 'var(--radius)',
                    }}
                  >
                    <span className="mono" style={{ width: 20, color: 'var(--text-dim)' }}>
                      #{idx + 1}
                    </span>
                    <select
                      className="pda-select"
                      style={{ flex: 1, minWidth: 140 }}
                      value={slot.item_id}
                      onChange={(e) => updateSlot(idx, { item_id: e.target.value })}
                    >
                      {artefacts.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name}
                        </option>
                      ))}
                    </select>
                    <div className="row" style={{ gap: 4 }}>
                      <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>Кач.%</span>
                      <input
                        type="number"
                        min={50}
                        max={150}
                        className="pda-input mono"
                        style={{ width: 64 }}
                        value={slot.quality_pct}
                        onChange={(e) => updateSlot(idx, { quality_pct: Math.min(150, Math.max(0, Number(e.target.value))) })}
                      />
                    </div>
                    <div className="row" style={{ gap: 4 }}>
                      <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>Зат.</span>
                      <input
                        type="number"
                        min={0}
                        max={15}
                        className="pda-input mono"
                        style={{ width: 54 }}
                        value={slot.upgrade}
                        onChange={(e) => updateSlot(idx, { upgrade: Math.min(15, Math.max(0, Number(e.target.value))) })}
                      />
                    </div>
                    <button className="pda-btn icon-only sm danger" onClick={() => removeSlot(idx)}>
                      <Trash2 size={12} strokeWidth={1.6} />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            {/* Saved Builds Library */}
            <div className="pda-panel stack">
              <div className="pda-panel-header" style={{ marginBottom: 4 }}>
                <span className="pda-panel-title">Сохранённые сборки ({saved.length})</span>
              </div>
              <div className="stack" style={{ gap: 6 }}>
                {saved.map((b) => (
                  <div
                    key={b.id}
                    className="row-between"
                    style={{ padding: '7px 10px', background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: 'var(--radius)' }}
                  >
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 12.5 }}>{b.name}</div>
                      <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        EHP {b.summary_ehp?.toFixed(1) ?? '—'} · Пул. {b.summary_br?.toFixed(1) ?? '—'} · Скор. {b.summary_speed?.toFixed(1) ?? '—'}%
                      </div>
                    </div>
                    <div className="row">
                      <button
                        className="pda-btn sm"
                        onClick={() => {
                          setInput(b.input);
                          setBuildName(b.name);
                        }}
                      >
                        Загрузить
                      </button>
                      <button
                        className="pda-btn icon-only sm danger"
                        onClick={async () => {
                          await api.deleteBuild(b.id);
                          setSaved((prev) => prev.filter((x) => x.id !== b.id));
                        }}
                      >
                        <Trash2 size={12} strokeWidth={1.6} />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Right: Live EHP & 5 Contaminations */}
          {result && (
            <div className="stack">
              <div className="pda-kpi-grid" style={{ gridTemplateColumns: 'repeat(2, 1fr)' }}>
                <div className="pda-kpi">
                  <div className="pda-kpi-label">Приведённое ХП (EHP)</div>
                  <div className="pda-kpi-value" style={{ color: 'var(--gold-bright)' }}>
                    {result.ehp.toFixed(1)}
                  </div>
                  <div className="pda-kpi-sub mono">Живучесть: {result.vitality.toFixed(1)}%</div>
                </div>
                <div className="pda-kpi">
                  <div className="pda-kpi-label">Пулестойкость</div>
                  <div className="pda-kpi-value" style={{ color: 'var(--accent)' }}>
                    {result.bullet_resistance.toFixed(1)}
                  </div>
                  <div className="pda-kpi-sub mono">Скорость: {result.speed_pct.toFixed(1)}%</div>
                </div>
                <div className="pda-kpi">
                  <div className="pda-kpi-label">Эффективность лечения</div>
                  <div className="pda-kpi-value">{result.healing_effectiveness.toFixed(1)}%</div>
                  <div className="pda-kpi-sub mono">Выносливость: +{result.stamina_regen.toFixed(1)}%</div>
                </div>
                <div className="pda-kpi">
                  <div className="pda-kpi-label">Переносимый вес</div>
                  <div className="pda-kpi-value">+{result.carry_weight.toFixed(1)} кг</div>
                  <div className="pda-kpi-sub mono">Слотов занято: {input.artifacts.length}/{result.container_slots}</div>
                </div>
              </div>

              {result.warnings.length > 0 && (
                <div className="pda-panel stack" style={{ borderColor: 'rgba(200, 75, 75, 0.5)', background: 'var(--danger-dim)', gap: 5 }}>
                  {result.warnings.map((w, i) => (
                    <div key={i} className="row" style={{ fontSize: 12, color: '#f0a6a6' }}>
                      <AlertTriangle size={14} strokeWidth={1.7} />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}

              <div className="pda-panel stack">
                <div className="pda-panel-header" style={{ marginBottom: 4 }}>
                  <span className="pda-panel-title">Баланс 5 заражений (с учётом внутр. защиты)</span>
                </div>
                {result.contaminations.map((c) => {
                  const ratio = Math.min(100, Math.max(0, ((c.value + 1.5) / 3.0) * 100));
                  return (
                    <div key={c.key} className="stack" style={{ gap: 4 }}>
                      <div className="row-between" style={{ fontSize: 12 }}>
                        <span>{c.label}</span>
                        <span
                          className="mono"
                          style={{
                            fontWeight: 700,
                            color: c.overloaded ? 'var(--danger)' : c.value <= 0 ? 'var(--ok)' : 'var(--text)',
                          }}
                        >
                          {c.value > 0 ? `+${c.value.toFixed(2)}` : c.value.toFixed(2)} / порог {c.threshold.toFixed(2)}
                        </span>
                      </div>
                      <div className="pda-bar-track">
                        <div
                          className="pda-bar-fill"
                          style={{
                            width: `${ratio}%`,
                            background: c.overloaded ? 'var(--danger)' : c.value <= 0 ? 'var(--ok)' : 'var(--gold)',
                          }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      ) : (
        <div className="pda-panel stack">
          <div className="grid-2">
            <div>
              <label className="pda-label">Сборка A</label>
              <select className="pda-select" style={{ width: '100%' }} value={cmpA} onChange={(e) => setCmpA(e.target.value)}>
                {saved.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="pda-label">Сборка B</label>
              <select className="pda-select" style={{ width: '100%' }} value={cmpB} onChange={(e) => setCmpB(e.target.value)}>
                {saved.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {resA && resB && (
            <div className="pda-table-wrap">
              <table className="pda-table">
                <thead>
                  <tr>
                    <th>Показатель</th>
                    <th>Сборка A</th>
                    <th>Сборка B</th>
                    <th>Дельта (A - B)</th>
                  </tr>
                </thead>
                <tbody>
                  {(
                    [
                      ['Приведённое ХП (EHP)', resA.ehp, resB.ehp, ''],
                      ['Пулестойкость', resA.bullet_resistance, resB.bullet_resistance, ''],
                      ['Живучесть', resA.vitality, resB.vitality, '%'],
                      ['Скорость передвижения', resA.speed_pct, resB.speed_pct, '%'],
                      ['Эффективность лечения', resA.healing_effectiveness, resB.healing_effectiveness, '%'],
                      ['Переносимый вес', resA.carry_weight, resB.carry_weight, ' кг'],
                    ] as Array<[string, number, number, string]>
                  ).map(([label, a, b, unit]) => {
                    const diff = a - b;
                    return (
                      <tr key={label}>
                        <td style={{ color: 'var(--text-muted)' }}>{label}</td>
                        <td className="mono">{a.toFixed(1)}{unit}</td>
                        <td className="mono">{b.toFixed(1)}{unit}</td>
                        <td
                          className="mono"
                          style={{
                            fontWeight: 700,
                            color: diff > 0.05 ? 'var(--ok)' : diff < -0.05 ? 'var(--danger)' : 'var(--text-muted)',
                          }}
                        >
                          {diff > 0 ? `+${diff.toFixed(1)}` : diff.toFixed(1)}
                          {unit}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
