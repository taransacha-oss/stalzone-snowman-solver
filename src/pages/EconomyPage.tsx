import { useEffect, useState } from 'react';
import { attempt, NumberField, Tabs } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { EconomyResult } from '../types/ipc';

type Kind = 'battlepass' | 'arsenal' | 'donate';

const FIELDS: Record<Kind, Array<{ key: string; label: string; min: number; max?: number; step: number; initial: number }>> = {
  battlepass: [
    { key: 'current_level', label: t('Уровень сейчас'), min: 0, step: 1, initial: 140 },
    { key: 'target_level', label: t('Нужный уровень'), min: 1, step: 10, initial: 500 },
    { key: 'points_per_level', label: t('Очков на уровень'), min: 100, step: 100, initial: 1000 },
    { key: 'daily_points', label: t('Очков в день'), min: 100, step: 100, initial: 4500 },
    { key: 'days_left', label: t('Дней до конца сезона'), min: 1, step: 1, initial: 45 },
  ],
  arsenal: [
    { key: 'current_rep', label: t('Репутация сейчас'), min: 0, step: 100, initial: 2400 },
    { key: 'target_rep', label: t('Нужная репутация'), min: 0, step: 100, initial: 12000 },
    { key: 'rep_per_item', label: t('Репутации за предмет'), min: 1, step: 10, initial: 250 },
    { key: 'item_price', label: t('Цена предмета, ₽'), min: 0, step: 10000, initial: 180000 },
  ],
  donate: [
    { key: 'stalcoins', label: t('Цена в STALCOINS'), min: 1, step: 50, initial: 1000 },
    { key: 'auction_price', label: t('Цена на аукционе, ₽'), min: 0, step: 10000, initial: 1450000 },
    { key: 'auction_tax_pct', label: t('Комиссия, %'), min: 0, max: 25, step: 1, initial: 5 },
  ],
};
const KINDS = [
  { id: 'battlepass', label: t('Боевой пропуск') },
  { id: 'arsenal', label: t('Арсенал') },
  { id: 'donate', label: 'STALCOINS' },
] as const;
const CALC: Record<Kind, (p: Record<string, number>) => Promise<EconomyResult>> = {
  battlepass: api.calcBattlepass,
  arsenal: api.calcArsenal,
  donate: api.calcDonate,
};
const ACCENT = { ok: 'var(--ok)', gold: 'var(--gold)', danger: 'var(--danger)' } as const;

export function EconomyPage() {
  const [kind, setKind] = useState<Kind>('battlepass');
  const [values, setValues] = useState<Record<string, number>>(
    Object.fromEntries(Object.values(FIELDS).flatMap((f) => f.map((x) => [x.key, x.initial]))),
  );
  const [result, setResult] = useState<EconomyResult | null>(null);

  useEffect(() => {
    let cancelled = false;
    const params = Object.fromEntries(FIELDS[kind].map((f) => [f.key, values[f.key]]));
    attempt(() => CALC[kind](params)).then((r) => !cancelled && r && setResult(r));
    return () => {
      cancelled = true;
    };
  }, [kind, values]);

  return (
    <div className="stack">
      <div>
        <Tabs<Kind> value={kind} options={KINDS} onChange={setKind} />
      </div>
      <div className="split-main-side">
        {result && (
          <div className="pda-panel stack">
            <div>
              <div className="muted">{result.headline_label}</div>
              <div style={{ fontSize: 42, fontWeight: 700, letterSpacing: '-0.03em', color: 'var(--accent)', lineHeight: 1.2 }}>
                {result.headline_value}
              </div>
            </div>
            <table className="pda-table">
              <tbody>
                {result.rows.map((r) => (
                  <tr key={r.label}>
                    <td className="muted">{r.label}</td>
                    <td style={{ textAlign: 'right', fontWeight: 650, color: r.accent && ACCENT[r.accent] }}>{r.value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="pda-panel stack">
          {FIELDS[kind].map((f) => (
            <NumberField
              key={f.key}
              label={f.label}
              min={f.min}
              max={f.max}
              step={f.step}
              value={values[f.key]}
              onChange={(v) => setValues((prev) => ({ ...prev, [f.key]: v }))}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
