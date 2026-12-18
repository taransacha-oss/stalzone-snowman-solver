import { useEffect, useState } from 'react';
import { attempt, fmt, Kpi, NumberField, plural, Slider, Tabs } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { UpgradeCalcResult } from '../types/ipc';

const KINDS = [
  { id: 'gear', label: t('Снаряжение') },
  { id: 'artifact', label: t('Артефакт') },
] as const;

export function UpgradesPage() {
  const [kind, setKind] = useState<'gear' | 'artifact'>('gear');
  const [from, setFrom] = useState(0);
  const [to, setTo] = useState(15);
  const [toolPrice, setToolPrice] = useState(28000);
  const [partPrice, setPartPrice] = useState(16500);
  const [result, setResult] = useState<UpgradeCalcResult | null>(null);

  useEffect(() => {
    let cancelled = false;
    attempt(() => api.calcUpgrade(from, to, kind, toolPrice, partPrice)).then((r) => !cancelled && r && setResult(r));
    return () => {
      cancelled = true;
    };
  }, [from, to, kind, toolPrice, partPrice]);

  const gear = kind === 'gear';

  return (
    <div className="split-main-side">
      <div className="stack">
        {result && (
          <>
            <div className="pda-kpi-grid">
              <Kpi label={t('В среднем')} value={`${fmt(result.expected_cost)} ₽`} tone="accent" sub={plural(result.expected_attempts, 'попытка', 'попытки', 'попыток')} />
              <Kpi label={t('С запасом')} value={`${fmt(result.p90_cost)} ₽`} sub={t('хватит в 9 случаях из 10')} />
              <Kpi
                label={gear ? t('Инструменты и запаски') : t('Энергия и катализаторы')}
                value={`${fmt(result.expected_tools)} / ${fmt(result.expected_parts)}`}
                sub={t('гарант за {0} попыток', fmt(result.guaranteed_max_attempts))}
              />
            </div>
            <div className="pda-panel">
              <table className="pda-table">
                <thead>
                  <tr>
                    <th>{t('Уровень')}</th>
                    <th>{t('Шанс')}</th>
                    <th>{t('Попыток')}</th>
                    <th>{t('Гарант')}</th>
                    <th style={{ textAlign: 'right' }}>{t('Цена')}</th>
                  </tr>
                </thead>
                <tbody>
                  {result.steps.map((s) => (
                    <tr key={s.level}>
                      <td style={{ fontWeight: 650 }}>+{s.level}</td>
                      <td>
                        <span className="row nowrap">
                          <span className="pda-bar-track" style={{ width: 90 }}>
                            <span className="pda-bar-fill" style={{ display: 'block', width: `${s.base_chance_pct}%` }} />
                          </span>
                          {fmt(s.base_chance_pct)}%
                        </span>
                      </td>
                      <td>{fmt(s.expected_tries, 1)}</td>
                      <td>{s.pity_cap}</td>
                      <td style={{ textAlign: 'right' }}>{fmt(s.expected_cost)} ₽</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      <div className="pda-panel stack">
        <div>
          <Tabs<'gear' | 'artifact'> value={kind} options={KINDS} onChange={setKind} />
        </div>
        <Slider
          label={t('Сейчас')}
          min={0}
          max={14}
          value={from}
          format={(v) => `+${v}`}
          onChange={(v) => {
            setFrom(v);
            if (to <= v) setTo(v + 1);
          }}
        />
        <Slider
          label={t('Нужно')}
          min={1}
          max={15}
          value={to}
          format={(v) => `+${v}`}
          onChange={(v) => {
            setTo(v);
            if (from >= v) setFrom(v - 1);
          }}
        />
        <div className="fields">
          <NumberField label={gear ? t('Инструмент, ₽') : t('Энергия, ₽')} step={500} value={toolPrice} onChange={setToolPrice} />
          <NumberField label={gear ? t('Запаска, ₽') : t('Катализатор, ₽')} step={500} value={partPrice} onChange={setPartPrice} />
        </div>
      </div>
    </div>
  );
}
