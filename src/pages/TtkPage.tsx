import { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { Legend, LineChart, SERIES_COLORS } from '../components/Charts';
import { ItemSlot } from '../components/ItemPicker';
import { attempt, fmt, NumberField, plural, Slider, Tabs } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { ItemSummary, SavedBuild, TtkPoint, TtkResult } from '../types/ipc';

interface Setup {
  key: string;
  weapon: ItemSummary;
  bullet: ItemSummary | null;
  upgrade: number;
  color: string;
}

type HitZone = 'head' | 'body' | 'limbs';
const ZONES = [
  { id: 'head', label: t('Голова') },
  { id: 'body', label: t('Корпус') },
  { id: 'limbs', label: t('Ноги') },
] as const;
const METRICS = [
  { id: 'ttk', label: t('Время убийства') },
  { id: 'damage', label: t('Урон за выстрел') },
] as const;

/** Guns to start with, if the installed base has them: АК-15 and А-545. */
const STARTERS: Array<[string, string]> = [
  ['6wr5j', 'g5np'],
  ['wjo4p', 'vdjd'],
];

const reaches = (p: TtkPoint) => p.btk > 0;
const ttkText = (p: TtkPoint) => (reaches(p) ? t('{0} мс', fmt(p.ttk_ms)) : t('не достаёт'));

export function TtkPage() {
  const [builds, setBuilds] = useState<SavedBuild[]>([]);
  const [buildId, setBuildId] = useState('');
  const [armor, setArmor] = useState(410);
  const [vitality, setVitality] = useState(0);
  const [zone, setZone] = useState<HitZone>('head');
  const [metric, setMetric] = useState<'ttk' | 'damage'>('ttk');
  const [setups, setSetups] = useState<Setup[]>([]);
  const [results, setResults] = useState<Record<string, TtkResult>>({});

  useEffect(() => {
    attempt(() => api.listSavedBuilds()).then((b) => b && setBuilds(b));
    Promise.all(STARTERS.flat().map((id) => api.dbGetItem(id).catch(() => null))).then((found) => {
      const next = STARTERS.flatMap((_, i) => {
        const weapon = found[i * 2];
        return weapon ? [{ key: `s${i}`, weapon, bullet: found[i * 2 + 1], upgrade: 15, color: SERIES_COLORS[i] }] : [];
      });
      setSetups(next);
    });
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all(
      setups.map((s) =>
        attempt(() =>
          api.calcTtk({
            weapon_id: s.weapon.id,
            weapon_upgrade: s.upgrade,
            bullet_id: s.bullet?.id ?? null,
            target_bullet_res: armor,
            target_vitality: vitality,
            target_hp: 100,
            hit_zone: zone,
            max_distance: 150,
          }),
        ),
      ),
    ).then((res) => {
      if (cancelled) return;
      setResults(Object.fromEntries(res.flatMap((r, i) => (r ? [[setups[i].key, r]] : []))));
    });
    return () => {
      cancelled = true;
    };
  }, [setups, armor, vitality, zone]);

  const patch = (key: string, next: Partial<Setup>) =>
    setSetups((prev) => prev.map((s) => (s.key === key ? { ...s, ...next } : s)));

  const pickBuild = async (id: string) => {
    setBuildId(id);
    const build = builds.find((b) => b.id === id);
    const calc = build && (await attempt(() => api.calcBuild(build.input)));
    if (!calc) return;
    setArmor(Math.round(calc.bullet_resistance));
    setVitality(Math.round(calc.vitality));
  };

  const freeColor = SERIES_COLORS.find((c) => !setups.some((s) => s.color === c));
  const series = setups.flatMap((s) => {
    const r = results[s.key];
    if (!r) return [];
    return [
      {
        name: s.weapon.name,
        color: s.color,
        points: r.points
          .filter(reaches)
          .map((p) => ({ x: p.distance, y: metric === 'ttk' ? p.ttk_ms : p.damage_per_shot })),
      },
    ];
  });

  return (
    <div className="stack">
      <div className="pda-panel row" style={{ gap: 20, alignItems: 'flex-end' }}>
        <div>
          <span className="pda-label">{t('Куда стреляем')}</span>
          <Tabs<HitZone> value={zone} options={ZONES} onChange={setZone} />
        </div>
        {builds.length > 0 && (
          <label>
            <span className="pda-label">{t('Сборка противника')}</span>
            <select className="pda-select" style={{ width: 220 }} value={buildId} onChange={(e) => pickBuild(e.target.value)}>
              <option value="">{t('Своя')}</option>
              {builds.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <NumberField
          label={t('Пулестойкость')}
          width={136}
          step={10}
          value={armor}
          onChange={(v) => {
            setArmor(v);
            setBuildId('');
          }}
        />
        <NumberField
          label={t('Живучесть, +%')}
          width={136}
          min={-90}
          max={300}
          step={5}
          value={vitality}
          onChange={(v) => {
            setVitality(v);
            setBuildId('');
          }}
        />
      </div>

      <div className="grid-3">
        {setups.map((s) => {
          const r = results[s.key];
          return (
            <div key={s.key} className="pda-panel stack" style={{ position: 'relative', gap: 12, padding: 16 }}>
              <div style={{ position: 'absolute', left: 16, right: 16, top: 0, height: 3, borderRadius: 3, background: s.color }} />
              <ItemSlot
                title={t('Оружие')}
                category="weapon"
                exclude={(i) => i.category.startsWith('weapon/melee')}
                value={s.weapon}
                size={104}
                onPick={(i) => i && patch(s.key, { weapon: i as ItemSummary })}
              />
              <ItemSlot
                title={t('Патроны')}
                category="bullet"
                allowNone={t('Обычные')}
                emptyLabel={t('Обычные патроны')}
                value={s.bullet}
                size={48}
                onPick={(i) => patch(s.key, { bullet: i as ItemSummary | null })}
              />
              <Slider
                label={t('Заточка')}
                min={0}
                max={15}
                value={s.upgrade}
                format={(v) => `+${v}`}
                onChange={(v) => patch(s.key, { upgrade: v })}
              />
              {r && (
                <table className="pda-table">
                  <tbody>
                    {(
                      [
                        [t('{0} м', 10), r.point_10m],
                        [t('{0} м', 35), r.point_35m],
                        [t('{0} м', 75), r.point_75m],
                      ] as const
                    ).map(([label, p]) => (
                      <tr key={label}>
                        <td className="muted">{label}</td>
                        <td style={{ fontWeight: 650 }}>{ttkText(p)}</td>
                        <td className="muted" style={{ textAlign: 'right' }}>
                          {reaches(p) && plural(p.btk, 'пуля', 'пули', 'пуль')}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {setups.length > 1 && (
                <button
                  className="pda-btn ghost icon-only sm"
                  style={{ position: 'absolute', top: 12, right: 12 }}
                  title={t('Убрать')}
                  onClick={() => setSetups((prev) => prev.filter((x) => x.key !== s.key))}
                >
                  <X size={16} />
                </button>
              )}
            </div>
          );
        })}
        {freeColor && (
          <div className="pda-panel" style={{ padding: 16, display: 'grid' }}>
            <ItemSlot
              title={t('Оружие')}
              category="weapon"
              exclude={(i) => i.category.startsWith('weapon/melee')}
              value={null}
              emptyLabel={t('Добавить оружие')}
              size={104}
              onPick={(i) =>
                i &&
                setSetups((prev) => [
                  ...prev,
                  { key: `s${Date.now()}`, weapon: i as ItemSummary, bullet: null, upgrade: 15, color: freeColor },
                ])
              }
            />
          </div>
        )}
      </div>

      {series.length > 0 && (
        <div className="pda-panel stack">
          <div className="row-between">
            <Tabs<'ttk' | 'damage'> value={metric} options={METRICS} onChange={setMetric} />
            <Legend series={series} />
          </div>
          <LineChart
            ariaLabel={t('Зависимость от дистанции')}
            height={280}
            series={series}
            xTicks={[0, 25, 50, 75, 100, 125, 150]}
            formatX={(x) => t('{0} м', x)}
            formatY={(y) => (metric === 'ttk' ? t('{0} мс', fmt(y)) : fmt(y, y < 10 ? 1 : 0))}
          />
        </div>
      )}
    </div>
  );
}
