import { useEffect, useState, type ReactNode } from 'react';
import { ArrowLeftRight, Gavel, Hammer, Lock, Pin, Radar, SearchX, X, type LucideIcon } from 'lucide-react';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import { artifactQuality, MAX_QUALITY, MIN_QUALITY, QUALITIES } from '../lib/quality';
import type { ItemDetail, ItemRef } from '../types/ipc';
import { ItemIcon } from './ItemIcon';
import { attempt, fmt, plural, Slider } from './ui';

export interface ItemGrade {
  level: number;
  quality: number;
}

export const PLAIN_GRADE: ItemGrade = { level: 0, quality: 100 };

/** Multipliers and bonuses that do nothing only make the list longer. */
const NO_EFFECT = new Set(['x1', '0%', '+0%']);

const TONE_COLOR = { good: 'var(--ok)', bad: 'var(--danger)', neutral: undefined };
const SHOWN_SOURCES = 2;
const SHOWN_USES = 10;

/** Upgrade level and artifact rarity. Only the controls the item really has are shown. */
export function GradeControls({
  upgradable,
  hasQuality,
  grade,
  onChange,
}: {
  upgradable: boolean;
  hasQuality: boolean;
  grade: ItemGrade;
  onChange: (next: ItemGrade) => void;
}) {
  const current = artifactQuality(grade.quality);
  return (
    <div className="stack" style={{ gap: 14 }}>
      {hasQuality && (
        <div>
          <div className="rarity-row" role="radiogroup" aria-label={t('Редкость')}>
            {QUALITIES.map((q) => (
              <button
                key={q.rank}
                role="radio"
                aria-checked={q === current}
                className={`rarity rank-${q.rank} ${q === current ? 'active' : ''}`}
                title={`${q.label}: ${q.from}–${q.to}%`}
                onClick={() => onChange({ ...grade, quality: q.to })}
              />
            ))}
          </div>
          <Slider
            label={current.label}
            min={MIN_QUALITY}
            max={MAX_QUALITY}
            value={grade.quality}
            format={(v) => `${v}%`}
            onChange={(quality) => onChange({ ...grade, quality })}
          />
        </div>
      )}
      {upgradable && (
        <Slider
          label={t('Заточка')}
          min={0}
          max={15}
          value={grade.level}
          format={(v) => `+${v}`}
          onChange={(level) => onChange({ ...grade, level })}
        />
      )}
    </div>
  );
}

function ItemRefs({ items, onOpen }: { items: ItemRef[]; onOpen: (id: string) => void }) {
  return (
    <div className="row" style={{ gap: 8, alignItems: 'flex-start' }}>
      {items.map((i, k) => (
        <button key={`${i.item_id}_${k}`} className="ref-item" title={i.name} onClick={() => onOpen(i.item_id)}>
          <ItemIcon src={i.icon_url} rank={i.rank} size={50} />
          {i.amount > 1 && <span className="small mono muted">×{fmt(i.amount)}</span>}
        </button>
      ))}
    </div>
  );
}

function Source({ icon: Icon, title, note, children }: { icon: LucideIcon; title: ReactNode; note?: string; children?: ReactNode }) {
  return (
    <div className="row nowrap" style={{ alignItems: 'flex-start', gap: 12 }}>
      <Icon size={19} strokeWidth={1.8} color="var(--accent)" style={{ flexShrink: 0, marginTop: 2 }} />
      <div className="grow stack" style={{ gap: 8 }}>
        <div>
          <div style={{ fontWeight: 600 }}>{title}</div>
          {note && <div className="small dim">{note}</div>}
        </div>
        {children}
      </div>
    </div>
  );
}

function Sources({ item, onOpen }: { item: ItemDetail; onOpen: (id: string) => void }) {
  const [all, setAll] = useState(false);
  useEffect(() => setAll(false), [item.id]);

  const barter = all ? item.barter : item.barter.slice(0, SHOWN_SOURCES);
  const crafts = all ? item.crafts : item.crafts.slice(0, SHOWN_SOURCES);
  const hidden =
    item.barter.length - barter.length +
    item.crafts.length - crafts.length +
    (all ? 0 : barter.reduce((n, b) => n + Math.max(0, b.offers.length - 1), 0));
  const unknown = !item.from_anomaly && item.barter.length === 0 && item.crafts.length === 0;

  return (
    <div className="stack" style={{ gap: 16 }}>
      <b>{t('Как получить')}</b>
      {item.from_anomaly && (
        <Source icon={Radar} title={t('Найти в аномалии')} note={t('Нужен детектор артефактов и защита от этой аномалии')} />
      )}
      {barter.map((b, i) => (
        <Source
          key={`b${i}`}
          icon={ArrowLeftRight}
          title={b.places.join(', ')}
          note={b.level > 0 ? t('Обмен, нужен уровень поселения {0}', b.level) : t('Обмен')}
        >
          {(all ? b.offers : b.offers.slice(0, 1)).map((o, k) => (
            <div key={k} className="stack" style={{ gap: 6 }}>
              {k > 0 && <span className="small dim">{t('или')}</span>}
              <ItemRefs items={o.items} onOpen={onOpen} />
              {o.money > 0 && <b className="small">+ {fmt(o.money)} ₽</b>}
              {o.trade_coins > 0 && <b className="small">+ {plural(o.trade_coins, 'обменная монета', 'обменные монеты', 'обменных монет')}</b>}
            </div>
          ))}
        </Source>
      ))}
      {crafts.map((c, i) => (
        <Source
          key={`c${i}`}
          icon={Hammer}
          title={c.amount > 1 ? t('{0}, выходит ×{1}', c.bench, c.amount) : c.bench}
          note={[t('Убежище, {0} энергии', fmt(c.energy)), ...c.skills].join(' · ')}
        >
          <ItemRefs items={c.items} onOpen={onOpen} />
        </Source>
      ))}
      {item.tradable ? (
        <Source icon={Gavel} title={t('Купить на аукционе')} note={t('Если его продают другие игроки')} />
      ) : (
        <Source icon={Lock} title={t('На аукционе не купить')} note={t('Предмет сразу привязывается к персонажу')} />
      )}
      {unknown && (
        <Source
          icon={SearchX}
          title={t('Обмена и рецепта нет')}
          note={t('Открытые данные игры не говорят, где он выпадает: это может быть лут, задание, событие или магазин')}
        />
      )}
      {(hidden > 0 || all) && (
        <button className="pda-btn ghost sm" style={{ alignSelf: 'flex-start' }} onClick={() => setAll(!all)}>
          {all ? t('Свернуть') : t('Ещё варианты: {0}', hidden)}
        </button>
      )}
    </div>
  );
}

function Uses({ title, items, onOpen }: { title: string; items: ItemRef[]; onOpen: (id: string) => void }) {
  const [all, setAll] = useState(false);
  if (items.length === 0) return null;
  return (
    <div className="stack" style={{ gap: 10 }}>
      <b>{title}</b>
      <ItemRefs items={all ? items : items.slice(0, SHOWN_USES)} onOpen={onOpen} />
      {items.length > SHOWN_USES && !all && (
        <button className="pda-btn ghost sm" style={{ alignSelf: 'flex-start' }} onClick={() => setAll(true)}>
          {t('Показать все: {0}', items.length)}
        </button>
      )}
    </div>
  );
}

interface ItemDetailsProps {
  itemId: string;
  grade: ItemGrade;
  pinned: boolean;
  onGrade: (next: ItemGrade) => void;
  onPin: (id: string) => void;
  onOpen: (id: string) => void;
  onClose: () => void;
}

export function ItemDetails({ itemId, grade, pinned, onGrade, onPin, onOpen, onClose }: ItemDetailsProps) {
  const [item, setItem] = useState<ItemDetail | null>(null);
  const [plain, setPlain] = useState<ItemDetail | null>(null);

  useEffect(() => {
    let cancelled = false;
    attempt(() => api.dbGetItem(itemId, grade.level, grade.quality)).then((d) => !cancelled && d && setItem(d));
    return () => {
      cancelled = true;
    };
  }, [itemId, grade.level, grade.quality]);

  useEffect(() => {
    let cancelled = false;
    attempt(() => api.dbGetItem(itemId)).then((d) => !cancelled && d && setPlain(d));
    return () => {
      cancelled = true;
    };
  }, [itemId]);

  if (!item) return null;
  const rank = item.has_quality ? artifactQuality(grade.quality).rank : item.rank;
  const plainValue = (key: string) => (plain?.id === item.id ? plain.stats.find((s) => s.key === key)?.value : undefined);

  return (
    <aside className="pda-panel stack item-details" style={{ gap: 20 }}>
      <div style={{ position: 'relative', display: 'grid', justifyItems: 'center', gap: 12, textAlign: 'center' }}>
        <button
          className="pda-btn ghost icon-only sm"
          style={{ position: 'absolute', top: -6, right: -8 }}
          title={t('Закрыть')}
          onClick={onClose}
        >
          <X size={17} />
        </button>
        <ItemIcon src={item.icon_url} category={item.category} rank={rank} size={176} />
        <div>
          <div className={`rank-${rank} selectable`} style={{ fontSize: 19, fontWeight: 650, lineHeight: 1.25 }}>
            {item.name}
          </div>
          <div className="small dim" style={{ marginTop: 3 }}>
            {item.category_label}
          </div>
        </div>
        <button className="pda-btn" onClick={() => onPin(item.id)}>
          <Pin size={15} />
          {pinned ? t('Убрать из сравнения') : t('Сравнить')}
        </button>
      </div>

      {(item.upgradable || item.has_quality) && (
        <GradeControls upgradable={item.upgradable} hasQuality={item.has_quality} grade={grade} onChange={onGrade} />
      )}

      {item.stats.length > 0 && (
        <table className="pda-table">
          <tbody>
            {item.stats.filter((s) => s.changed || !NO_EFFECT.has(s.value)).map((s) => {
              const before = s.changed ? plainValue(s.key) : undefined;
              return (
                <tr key={s.key}>
                  <td className="muted">{s.label}</td>
                  <td style={{ textAlign: 'right', fontWeight: 600, color: TONE_COLOR[s.tone] }}>
                    {s.value}
                    {before && (
                      <span className="small dim" style={{ display: 'block', fontWeight: 450 }}>
                        {t('было {0}', before)}
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {item.has_quality && grade.level >= 5 && (
        <div className="small dim">
          {t('За каждые 5 уровней заточки артефакт открывает ещё одно свойство. Их в открытых данных игры нет.')}
        </div>
      )}

      {item.description && (
        <div className="small muted selectable" style={{ whiteSpace: 'pre-line' }}>
          {item.description}
        </div>
      )}

      <Sources item={item} onOpen={onOpen} />
      <Uses key={`b_${item.id}`} title={t('За него дают в обмене')} items={item.used_in_barter} onOpen={onOpen} />
      <Uses key={`c_${item.id}`} title={t('Из него делают в убежище')} items={item.used_in_crafts} onOpen={onOpen} />
    </aside>
  );
}
