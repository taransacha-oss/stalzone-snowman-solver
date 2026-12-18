import { useEffect, useMemo, useState } from 'react';
import { Wrench } from 'lucide-react';
import { api } from '../lib/ipc';
import type { AttachmentItem, ItemSummary, ModuleCalcResult } from '../types/ipc';

const STAT_LABELS: Record<string, { label: string; unit: string; lowerIsBetter: boolean }> = {
  recoil: { label: 'Вертикальная отдача', unit: '°', lowerIsBetter: true },
  h_recoil: { label: 'Горизонтальная отдача', unit: '°', lowerIsBetter: true },
  spread: { label: 'Разброс в прицеле', unit: '°', lowerIsBetter: true },
  hip_spread: { label: 'Разброс от бедра', unit: '°', lowerIsBetter: true },
  aim_switch: { label: 'Скорость прицеливания', unit: ' с', lowerIsBetter: true },
  draw_time: { label: 'Время доставания', unit: ' с', lowerIsBetter: true },
  reload: { label: 'Перезарядка', unit: ' с', lowerIsBetter: true },
  weight: { label: 'Итоговый вес', unit: ' кг', lowerIsBetter: true },
};

export function ModulesPage() {
  const [weapons, setWeapons] = useState<ItemSummary[]>([]);
  const [weaponId, setWeaponId] = useState('w_ak15');
  const [compatible, setCompatible] = useState<AttachmentItem[]>([]);
  const [selectedBySlot, setSelectedBySlot] = useState<Record<string, string>>({});
  const [calc, setCalc] = useState<ModuleCalcResult | null>(null);

  useEffect(() => {
    api.dbSearchItems('', 'weapon', undefined, 120).then((w) => {
      setWeapons(w);
      if (w.length > 0 && !w.some((x) => x.id === weaponId)) {
        setWeaponId(w[0].id);
      }
    });
  }, []);

  useEffect(() => {
    api.getCompatibleAttachments(weaponId).then((atts) => {
      setCompatible(atts);
      setSelectedBySlot({});
    });
  }, [weaponId]);

  const slots = useMemo(() => {
    const groups = new Map<string, AttachmentItem[]>();
    for (const a of compatible) {
      const list = groups.get(a.slot) ?? [];
      list.push(a);
      groups.set(a.slot, list);
    }
    return Array.from(groups.entries());
  }, [compatible]);

  useEffect(() => {
    const ids = Object.values(selectedBySlot).filter(Boolean);
    api.calcModules(weaponId, ids).then(setCalc);
  }, [weaponId, selectedBySlot]);

  return (
    <div className="split-main-side">
      <div className="pda-panel stack">
        <div className="pda-panel-header" style={{ marginBottom: 4 }}>
          <span className="pda-panel-title">
            <Wrench size={14} strokeWidth={1.6} style={{ color: 'var(--accent)' }} />
            Оружие и совместимые модули EXBO
          </span>
          <button className="pda-btn sm" onClick={() => setSelectedBySlot({})}>
            Снять все обвесы
          </button>
        </div>

        <div>
          <label className="pda-label">Базовое оружие</label>
          <select
            className="pda-select"
            style={{ width: '100%' }}
            value={weaponId}
            onChange={(e) => setWeaponId(e.target.value)}
          >
            {weapons.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        </div>

        <div className="stack" style={{ gap: 10 }}>
          {slots.map(([slotName, list]) => (
            <div key={slotName}>
              <label className="pda-label">{slotName}</label>
              <select
                className="pda-select"
                style={{ width: '100%' }}
                value={selectedBySlot[slotName] ?? ''}
                onChange={(e) => setSelectedBySlot((prev) => ({ ...prev, [slotName]: e.target.value }))}
              >
                <option value="">Не установлен</option>
                {list.map((att) => (
                  <option key={att.id} value={att.id}>
                    {att.name} ({Object.entries(att.modifiers)
                      .map(([k, v]) => `${k}: ${v > 0 ? `+${v}` : v}${k === 'weight' ? 'кг' : '%'}`)
                      .join(', ')})
                  </option>
                ))}
              </select>
            </div>
          ))}
        </div>
      </div>

      <div className="pda-panel stack">
        <div className="pda-panel-header" style={{ marginBottom: 4 }}>
          <span className="pda-panel-title">Сравнение характеристик: База -&gt; Мод</span>
          <span className="pda-tag accent">{calc?.weapon_name}</span>
        </div>

        {calc && (
          <div className="pda-table-wrap">
            <table className="pda-table">
              <thead>
                <tr>
                  <th>Характеристика</th>
                  <th>База</th>
                  <th>С модулями</th>
                  <th style={{ textAlign: 'right' }}>Дельта</th>
                </tr>
              </thead>
              <tbody>
                {Object.keys(calc.base).map((key) => {
                  const meta = STAT_LABELS[key] ?? { label: key, unit: '', lowerIsBetter: true };
                  const delta = calc.deltas_pct[key] ?? 0;
                  const good = meta.lowerIsBetter ? delta < -0.1 : delta > 0.1;
                  const bad = meta.lowerIsBetter ? delta > 0.1 : delta < -0.1;
                  return (
                    <tr key={key}>
                      <td style={{ color: 'var(--text-muted)' }}>{meta.label}</td>
                      <td className="mono">
                        {calc.base[key]}
                        {meta.unit}
                      </td>
                      <td className="mono" style={{ fontWeight: 700 }}>
                        {calc.modified[key]}
                        {meta.unit}
                      </td>
                      <td
                        className="mono"
                        style={{
                          textAlign: 'right',
                          fontWeight: 700,
                          color: good ? 'var(--ok)' : bad ? 'var(--danger)' : 'var(--text-dim)',
                        }}
                      >
                        {delta > 0 ? `+${delta.toFixed(1)}%` : `${delta.toFixed(1)}%`}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
