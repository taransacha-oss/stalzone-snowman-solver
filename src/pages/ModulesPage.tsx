import { useEffect, useMemo, useState } from 'react';
import { RotateCcw, Wrench } from 'lucide-react';
import { ItemSlot, type PickerItem } from '../components/ItemPicker';
import { attempt, Empty, fmt, signed } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { AttachmentItem, ItemSummary, ModuleCalcResult } from '../types/ipc';

const STARTER_ID = '6wr5j'; // АК-15

export function ModulesPage() {
  const [weapon, setWeapon] = useState<PickerItem | null>(null);
  const [compatible, setCompatible] = useState<AttachmentItem[] | null>(null);
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const [calc, setCalc] = useState<ModuleCalcResult | null>(null);

  useEffect(() => {
    api
      .dbGetItem(STARTER_ID)
      .catch(() => null)
      .then((w) => w && setWeapon((prev) => prev ?? w));
  }, []);

  useEffect(() => {
    if (!weapon) return;
    let cancelled = false;
    setChosen({});
    setCompatible(null);
    attempt(() => api.getCompatibleAttachments(weapon.id)).then((a) => !cancelled && setCompatible(a ?? []));
    return () => {
      cancelled = true;
    };
  }, [weapon]);

  useEffect(() => {
    if (!weapon) return;
    let cancelled = false;
    attempt(() => api.calcModules(weapon.id, Object.values(chosen))).then((r) => !cancelled && r && setCalc(r));
    return () => {
      cancelled = true;
    };
  }, [weapon, chosen]);

  const slots = useMemo(() => {
    const groups = new Map<string, PickerItem[]>();
    for (const a of compatible ?? []) {
      const item = { id: a.id, name: a.name, rank: a.rank, icon_url: a.icon_url, category: 'attachment', note: a.effects.join(' · ') };
      groups.set(a.slot, [...(groups.get(a.slot) ?? []), item]);
    }
    return [...groups];
  }, [compatible]);

  return (
    <div className="split-main-side">
      <div className="stack">
        <div className="pda-panel">
          <ItemSlot
            title={t('Оружие')}
            category="weapon"
            exclude={(i) => i.category.startsWith('weapon/melee')}
            value={weapon}
            sub={(weapon as ItemSummary | null)?.category_label}
            size={128}
            emptyLabel={t('Выбрать оружие')}
            onPick={(i) => i && setWeapon(i)}
          />
        </div>

        {compatible?.length === 0 ? (
          <div className="pda-panel">
            <Empty icon={Wrench}>{t('На это оружие обвесы не ставятся.')}</Empty>
          </div>
        ) : (
          <div className="grid-2">
            {slots.map(([slot, items]) => {
              const value = items.find((i) => i.id === chosen[slot]) ?? null;
              return (
                <div key={slot} className="pda-panel" style={{ padding: 14 }}>
                  <span className="pda-label">{slot}</span>
                  <ItemSlot
                    title={slot}
                    items={items}
                    allowNone={t('Пусто')}
                    emptyLabel={t('Поставить')}
                    value={value}
                    sub={value?.note}
                    size={76}
                    onPick={(i) =>
                      setChosen((prev) => {
                        const next = { ...prev };
                        if (i) next[slot] = i.id;
                        else delete next[slot];
                        return next;
                      })
                    }
                  />
                </div>
              );
            })}
          </div>
        )}
      </div>

      {calc && (
        <div className="pda-panel" style={{ position: 'sticky', top: 0 }}>
          <div className="pda-panel-header">
            <span className="pda-panel-title">{t('Что изменится')}</span>
            {Object.keys(chosen).length > 0 && (
              <button className="pda-btn ghost sm" onClick={() => setChosen({})}>
                <RotateCcw size={15} />
                {t('Снять всё')}
              </button>
            )}
          </div>
          <table className="pda-table">
            <tbody>
              {calc.stats
                .filter((st) => st.base !== 0 || st.modified !== 0)
                .map((st) => {
                  const changed = Math.abs(st.delta) > 0.0005;
                  const better = st.delta > 0 === st.higher_is_better;
                  return (
                    <tr key={st.key}>
                      <td className="muted">{st.label}</td>
                      <td style={{ textAlign: 'right', fontWeight: 600 }}>
                        {fmt(st.modified, Number.isInteger(st.modified) ? 0 : 2)} {st.unit}
                      </td>
                      <td
                        style={{
                          textAlign: 'right',
                          width: 86,
                          fontWeight: 650,
                          color: !changed ? 'var(--text-dim)' : better ? 'var(--ok)' : 'var(--danger)',
                        }}
                      >
                        {!changed ? '—' : st.base === 0 ? signed(st.delta) : `${signed(st.delta_pct)}%`}
                      </td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
