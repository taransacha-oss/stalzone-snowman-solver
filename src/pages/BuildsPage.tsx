import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Biohazard,
  Brain,
  Flame,
  Plus,
  Radiation,
  Save,
  Scale,
  Snowflake,
  Trash2,
  X,
  type LucideIcon,
} from 'lucide-react';
import { ItemIcon } from '../components/ItemIcon';
import { ItemPickerModal, ItemSlot } from '../components/ItemPicker';
import { attempt, ConfirmButton, fmt, Kpi, Modal, NumberField, plural, signed, Slider, toast } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import { artifactQuality, MAX_QUALITY, MIN_QUALITY } from '../lib/quality';
import type {
  ArtifactSlotInput,
  BuildCalcResult,
  BuildInput,
  ContaminationMetric,
  ItemSummary,
  SavedBuild,
} from '../types/ipc';

const DRAFT_KEY = 'stalzone.build.draft';
const EMPTY_BUILD: BuildInput = { armor_id: null, armor_upgrade: 15, container_id: null, artifacts: [] };

const CONTAMINATION: Record<ContaminationMetric['key'], { icon: LucideIcon; label: string }> = {
  radiation: { icon: Radiation, label: t('Радиация') },
  bio: { icon: Biohazard, label: t('Биозаражение') },
  psy: { icon: Brain, label: t('Пси-излучение') },
  thermal: { icon: Flame, label: t('Температура') },
  frost: { icon: Snowflake, label: t('Холод') },
};

const COMPARE_ROWS: Array<[string, keyof BuildCalcResult, string]> = [
  [t('Приведённое здоровье'), 'ehp', ''],
  [t('Пулестойкость'), 'bullet_resistance', ''],
  [t('Живучесть'), 'vitality', '%'],
  [t('Скорость'), 'speed_pct', '%'],
  [t('Лечение'), 'healing_effectiveness', '%'],
  [t('Выносливость'), 'stamina_regen', '%'],
  [t('Переносимый вес'), 'carry_weight', t(' кг')],
];

function loadDraft(): { name: string; input: BuildInput } | null {
  try {
    const raw = localStorage.getItem(DRAFT_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function CompareModal({ builds, onClose }: { builds: SavedBuild[]; onClose: () => void }) {
  const [ids, setIds] = useState([builds[0].id, builds[1].id]);
  const [results, setResults] = useState<Array<BuildCalcResult | undefined>>([]);

  useEffect(() => {
    let cancelled = false;
    Promise.all(
      ids.map((id) => {
        const b = builds.find((x) => x.id === id);
        return b ? attempt(() => api.calcBuild(b.input)) : undefined;
      }),
    ).then((r) => !cancelled && setResults(r));
    return () => {
      cancelled = true;
    };
  }, [ids, builds]);

  const [a, b] = results;
  return (
    <Modal title={t('Сравнение сборок')} width={680} onClose={onClose}>
      <table className="pda-table">
        <thead>
          <tr>
            <th />
            {ids.map((id, i) => (
              <th key={i} style={{ textAlign: 'right' }}>
                <select
                  className="pda-select"
                  style={{ maxWidth: 210 }}
                  value={id}
                  onChange={(e) => setIds(ids.map((x, k) => (k === i ? e.target.value : x)))}
                >
                  {builds.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name}
                    </option>
                  ))}
                </select>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {a &&
            b &&
            COMPARE_ROWS.map(([label, key, unit]) => {
              const [va, vb] = [a[key] as number, b[key] as number];
              const cell = (v: number, other: number) => (
                <td
                  style={{
                    textAlign: 'right',
                    fontWeight: v - other > 0.05 ? 700 : 450,
                    color: v - other > 0.05 ? 'var(--ok)' : undefined,
                  }}
                >
                  {fmt(v, 1)}
                  {unit}
                </td>
              );
              return (
                <tr key={key}>
                  <td className="muted">{label}</td>
                  {cell(va, vb)}
                  {cell(vb, va)}
                </tr>
              );
            })}
        </tbody>
      </table>
    </Modal>
  );
}

export function BuildsPage() {
  const [known, setKnown] = useState<Record<string, ItemSummary>>({});
  const [saved, setSaved] = useState<SavedBuild[]>([]);
  const [name, setName] = useState('');
  const [input, setInput] = useState<BuildInput>(EMPTY_BUILD);
  const [ready, setReady] = useState(false);
  const [result, setResult] = useState<BuildCalcResult | null>(null);
  const [adding, setAdding] = useState(false);
  const [comparing, setComparing] = useState(false);

  useEffect(() => {
    Promise.all([
      attempt(() => api.dbSearchItems('', 'armor', undefined, 500)),
      attempt(() => api.dbSearchItems('', 'containers', undefined, 200)),
      attempt(() => api.dbSearchItems('', 'artefact', undefined, 500)),
      attempt(() => api.listSavedBuilds()),
    ]).then(([armor = [], containers = [], artefacts = [], builds = []]) => {
      const all = Object.fromEntries([...armor, ...containers, ...artefacts].map((i) => [i.id, i]));
      setKnown(all);
      setSaved(builds);

      const draft = loadDraft() ?? (builds[0] ? { name: builds[0].name, input: builds[0].input } : null);
      if (draft) {
        // Items can disappear from the base after an update.
        const keep = (id?: string | null) => (id && all[id] ? id : null);
        setName(draft.name);
        setInput({
          ...draft.input,
          armor_id: keep(draft.input.armor_id),
          container_id: keep(draft.input.container_id),
          artifacts: draft.input.artifacts.filter((s) => all[s.item_id]),
        });
      }
      setReady(true);
    });
  }, []);

  useEffect(() => {
    if (!ready) return;
    localStorage.setItem(DRAFT_KEY, JSON.stringify({ name, input }));
    let cancelled = false;
    attempt(() => api.calcBuild(input)).then((r) => !cancelled && r && setResult(r));
    return () => {
      cancelled = true;
    };
  }, [ready, name, input]);

  const slots = result?.container_slots ?? 0;
  const overflow = input.artifacts.length > slots;
  const updateSlot = (idx: number, patch: Partial<ArtifactSlotInput>) =>
    setInput((prev) => ({ ...prev, artifacts: prev.artifacts.map((a, i) => (i === idx ? { ...a, ...patch } : a)) }));

  const save = async () => {
    const item = await attempt(() => api.saveBuild(name, input));
    if (!item) return;
    setSaved((prev) => [item, ...prev]);
    setName(item.name);
    toast(t('Сохранено: {0}', item.name));
  };

  const armor = input.armor_id ? (known[input.armor_id] ?? null) : null;
  const container = input.container_id ? (known[input.container_id] ?? null) : null;
  const emptySlots = useMemo(() => Math.max(0, slots - input.artifacts.length), [slots, input.artifacts.length]);

  return (
    <div className="split-main-side">
      <div className="stack">
        <div className="pda-panel stack">
          <div className="grid-2">
            <div className="stack" style={{ gap: 12 }}>
              <ItemSlot
                title={t('Броня')}
                category="armor"
                allowNone={t('Без брони')}
                emptyLabel={t('Выбрать броню')}
                value={armor}
                sub={armor ? `+${input.armor_upgrade}` : undefined}
                size={96}
                onPick={(i) => setInput({ ...input, armor_id: i?.id ?? null })}
              />
              {armor && (
                <Slider
                  label={t('Заточка')}
                  min={0}
                  max={15}
                  value={input.armor_upgrade}
                  format={(v) => `+${v}`}
                  onChange={(v) => setInput({ ...input, armor_upgrade: v })}
                />
              )}
            </div>
            <ItemSlot
              title={t('Контейнер')}
              category="containers"
              allowNone={t('Без контейнера')}
              emptyLabel={t('Выбрать контейнер')}
              value={container}
              sub={container && result ? t('{0} · защита {1}%', plural(slots, 'ячейка', 'ячейки', 'ячеек'), fmt(result.container_inner_protection)) : undefined}
              size={96}
              onPick={(i) => setInput({ ...input, container_id: i?.id ?? null })}
            />
          </div>
        </div>

        <div className="pda-panel stack">
          <div className="pda-panel-header">
            <span className="pda-panel-title">{t('Артефакты')}</span>
            {container && (
              <span className={overflow ? 'pda-tag danger' : 'small dim'}>
                {t('{0} из {1}', input.artifacts.length, slots)}
              </span>
            )}
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(176px, 1fr))', gap: 12 }}>
            {input.artifacts.map((slot, idx) => {
              const art = known[slot.item_id];
              const quality = artifactQuality(slot.quality_pct);
              return (
                <div
                  key={idx}
                  className="stack"
                  style={{ position: 'relative', gap: 10, padding: 12, background: 'var(--surface-2)', borderRadius: 14 }}
                >
                  <button
                    className="pda-btn ghost icon-only sm"
                    style={{ position: 'absolute', top: 6, right: 6 }}
                    title={t('Убрать')}
                    onClick={() => setInput({ ...input, artifacts: input.artifacts.filter((_, i) => i !== idx) })}
                  >
                    <X size={16} />
                  </button>
                  <div style={{ display: 'grid', justifyItems: 'center', gap: 8, textAlign: 'center' }}>
                    <ItemIcon src={art?.icon_url} category="artefact" rank={quality.rank} size={92} />
                    <span style={{ maxWidth: '100%' }}>
                      <b className={`ellipsis rank-${quality.rank}`} style={{ display: 'block' }}>
                        {art?.name ?? slot.item_id}
                      </b>
                      <span className="small dim">{quality.label}</span>
                    </span>
                  </div>
                  <NumberField inline width={108} label={t('Качество')} min={MIN_QUALITY} max={MAX_QUALITY} value={slot.quality_pct} onChange={(v) => updateSlot(idx, { quality_pct: v })} />
                  <NumberField inline width={108} label={t('Заточка')} min={0} max={15} value={slot.upgrade} onChange={(v) => updateSlot(idx, { upgrade: v })} />
                </div>
              );
            })}
            {emptySlots > 0 && (
              <button className="slot-button slot-empty" style={{ minHeight: 150, flexDirection: 'column', gap: 8 }} onClick={() => setAdding(true)}>
                <Plus size={26} />
                {t('Ещё {0}', emptySlots)}
              </button>
            )}
          </div>
          {!container && <div className="dim">{t('Сначала выбери контейнер: от него зависит число артефактов.')}</div>}
        </div>

        {saved.length > 0 && (
          <div className="pda-panel stack">
            <div className="pda-panel-header">
              <span className="pda-panel-title">{t('Сохранённые')}</span>
              {saved.length > 1 && (
                <button className="pda-btn ghost sm" onClick={() => setComparing(true)}>
                  <Scale size={15} />
                  {t('Сравнить')}
                </button>
              )}
            </div>
            <div className="stack tight">
              {saved.map((b) => {
                const gear = [b.input.armor_id, b.input.container_id].flatMap((id) => (id && known[id] ? [known[id]] : []));
                return (
                  <div
                    key={b.id}
                    className="tile clickable"
                    role="button"
                    tabIndex={0}
                    onClick={() => {
                      setInput(b.input);
                      setName(b.name);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && e.target === e.currentTarget) {
                        setInput(b.input);
                        setName(b.name);
                      }
                    }}
                  >
                    {gear.map((g) => (
                      <ItemIcon key={g.id} src={g.icon_url} category={g.category} rank={g.rank} size={48} />
                    ))}
                    <span className="grow">
                      <b>{b.name}</b>
                      <span className="small dim" style={{ display: 'block' }}>
                        {t('Здоровье {0} · пулестойкость {1}', fmt(b.summary_ehp ?? 0), fmt(b.summary_br ?? 0))}
                      </span>
                    </span>
                    <ConfirmButton
                      icon={Trash2}
                      className="sm"
                      onConfirm={async () => {
                        await attempt(() => api.deleteBuild(b.id));
                        setSaved((prev) => prev.filter((x) => x.id !== b.id));
                      }}
                    />
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>

      <div className="stack" style={{ position: 'sticky', top: 0 }}>
        <div className="row nowrap">
          <input
            className="pda-input grow"
            style={{ background: 'var(--surface)' }}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={t('Название сборки')}
          />
          <button className="pda-btn primary" onClick={save}>
            <Save size={16} />
            {t('Сохранить')}
          </button>
        </div>

        {result && (
          <>
            <div className="grid-2" style={{ gap: 12, gridTemplateColumns: '1fr 1fr' }}>
              <Kpi label={t('Здоровье с защитой')} value={fmt(result.ehp)} tone="accent" sub={t('здоровье {0}', fmt(result.hp))} />
              <Kpi label={t('Пулестойкость')} value={fmt(result.bullet_resistance)} sub={t('живучесть {0}%', signed(result.vitality))} />
              <Kpi label={t('Скорость')} value={`${signed(result.speed_pct)}%`} sub={t('выносливость {0}%', signed(result.stamina_regen))} />
              <Kpi label={t('Лечение')} value={`${signed(result.healing_effectiveness)}%`} sub={t('вес {0} кг', signed(result.carry_weight))} />
            </div>

            {overflow && (
              <div className="notice danger">
                <AlertTriangle size={20} />
                {t('Артефактов больше, чем ячеек в контейнере.')}
              </div>
            )}

            <div className="pda-panel stack" style={{ gap: 14 }}>
              <span className="pda-panel-title">{t('Заражение')}</span>
              {result.contaminations.map((c) => {
                const { icon: Icon, label } = CONTAMINATION[c.key];
                const color = c.overloaded ? 'var(--danger)' : c.value <= 0 ? 'var(--ok)' : 'var(--gold)';
                return (
                  <div key={c.key} className="row nowrap" style={{ gap: 12 }}>
                    <Icon size={22} strokeWidth={1.7} color={color} />
                    <div className="grow">
                      <div className="row-between" style={{ marginBottom: 5 }}>
                        <span className="small muted">{label}</span>
                        <b className="mono small" style={{ color }}>
                          {c.overloaded ? t('выше порога {0}: ', fmt(c.threshold, 1)) : ''}
                          {signed(c.value, 2)}
                        </b>
                      </div>
                      <div className="pda-bar-track">
                        <div
                          className="pda-bar-fill"
                          style={{
                            width: `${Math.min(100, Math.max(0, (c.value / Math.max(0.01, c.threshold)) * 100))}%`,
                            background: color,
                          }}
                        />
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </div>

      {adding && (
        <ItemPickerModal
          title={t('Артефакт')}
          category="artefact"
          onClose={() => setAdding(false)}
          onPick={(i) => {
            if (!i) return;
            setInput((prev) => ({
              ...prev,
              artifacts: [...prev.artifacts, { item_id: i.id, quality_pct: 120, upgrade: 15 }],
            }));
          }}
        />
      )}
      {comparing && <CompareModal builds={saved} onClose={() => setComparing(false)} />}
    </div>
  );
}
