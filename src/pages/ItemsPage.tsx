import { useEffect, useMemo, useState } from 'react';
import { PackageSearch, Pin, Scale, Search } from 'lucide-react';
import { GradeControls, ItemDetails, PLAIN_GRADE, type ItemGrade } from '../components/ItemDetails';
import { ItemIcon } from '../components/ItemIcon';
import { attempt, Empty, fmt, Modal, toast } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import { artifactQuality } from '../lib/quality';
import type { CategoryEntry, ItemDetail, ItemStat, ItemSummary } from '../types/ipc';

interface ItemsPageProps {
  initialItemId?: string | null;
}

const PAGE = 120;
const MAX_SHOWN = 480;
const MAX_COMPARE = 4;
const ALL = 'all';
const RANKS = [
  { id: ALL, label: t('Любой ранг') },
  { id: 'LEGEND', label: t('Легенда') },
  { id: 'MASTER', label: t('Мастер') },
  { id: 'VETERAN', label: t('Ветеран') },
  { id: 'STALKER', label: t('Сталкер') },
  { id: 'NEWBIE', label: t('Новичок') },
];
const LOWER_IS_BETTER = /recoil|spread|reload|weight|draw|aim_switch|accumulation/;

/** A penalty grows with a positive number, a benefit such as "less damage" with a negative one. */
const isLowerBetter = (key: string, cells: Array<ItemStat | undefined>) =>
  LOWER_IS_BETTER.test(key) ||
  cells.some((c) => c?.numeric && (c.tone === 'bad' ? c.numeric > 0 : c.tone === 'good' && c.numeric < 0));

function CompareModal({ ids, initial, onClose }: { ids: string[]; initial: ItemGrade; onClose: () => void }) {
  const [grade, setGrade] = useState(initial);
  const [items, setItems] = useState<ItemDetail[]>([]);

  useEffect(() => {
    let cancelled = false;
    attempt(() => Promise.all(ids.map((id) => api.dbGetItem(id, grade.level, grade.quality)))).then(
      (res) => !cancelled && res && setItems(res.filter((i): i is ItemDetail => i !== null)),
    );
    return () => {
      cancelled = true;
    };
  }, [ids, grade]);

  const rows = new Map<string, string>();
  for (const item of items) for (const s of item.stats) rows.set(s.key, s.label);
  const upgradable = items.some((i) => i.upgradable);
  const hasQuality = items.some((i) => i.has_quality);

  return (
    <Modal title={t('Сравнение')} width={Math.max(620, 300 + ids.length * 190)} onClose={onClose}>
      {(upgradable || hasQuality) && (
        <div style={{ maxWidth: 420, margin: '0 auto 18px' }}>
          <GradeControls upgradable={upgradable} hasQuality={hasQuality} grade={grade} onChange={setGrade} />
        </div>
      )}
      <table className="pda-table">
        <thead>
          <tr>
            <th />
            {items.map((p) => {
              const rank = p.has_quality ? artifactQuality(grade.quality).rank : p.rank;
              return (
                <th key={p.id} style={{ textAlign: 'center', whiteSpace: 'normal', verticalAlign: 'top' }}>
                  <div style={{ display: 'grid', justifyItems: 'center', gap: 8 }}>
                    <ItemIcon src={p.icon_url} category={p.category} rank={rank} size={96} />
                    <span className={`rank-${rank}`} style={{ fontSize: 13.5, fontWeight: 600 }}>
                      {p.name}
                    </span>
                  </div>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {[...rows].map(([key, label]) => {
            const cells = items.map((p) => p.stats.find((s) => s.key === key));
            const nums = cells.flatMap((c) => (typeof c?.numeric === 'number' ? [c.numeric] : []));
            const best = isLowerBetter(key, cells) ? Math.min(...nums) : Math.max(...nums);
            const differs = new Set(nums).size > 1;
            return (
              <tr key={key}>
                <td className="muted">{label}</td>
                {cells.map((c, i) => {
                  const win = differs && c?.numeric === best;
                  return (
                    <td
                      key={items[i].id}
                      style={{ textAlign: 'center', fontWeight: win ? 700 : 450, color: win ? 'var(--ok)' : undefined }}
                    >
                      {c?.value ?? '—'}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </Modal>
  );
}

export function ItemsPage({ initialItemId }: ItemsPageProps) {
  const [query, setQuery] = useState('');
  const [section, setSection] = useState(ALL);
  const [group, setGroup] = useState('');
  const [rank, setRank] = useState(ALL);
  const [sections, setSections] = useState<CategoryEntry[]>([]);
  const [items, setItems] = useState<ItemSummary[] | null>(null);
  const [limit, setLimit] = useState(PAGE);
  const [selected, setSelected] = useState<string | null>(initialItemId ?? null);
  const [grade, setGrade] = useState<ItemGrade>(PLAIN_GRADE);
  const [pinned, setPinned] = useState<ItemSummary[]>([]);
  const [compareOpen, setCompareOpen] = useState(false);

  const category = group || section;

  useEffect(() => {
    attempt(() => api.dbListCategories()).then((c) => c && setSections(c));
  }, []);

  useEffect(() => setLimit(PAGE), [query, category, rank]);

  useEffect(() => {
    let cancelled = false;
    attempt(() => api.dbSearchItems(query, category, rank, limit)).then((res) => {
      if (!cancelled) setItems(res ?? []);
    });
    return () => {
      cancelled = true;
    };
  }, [query, category, rank, limit]);

  useEffect(() => {
    if (initialItemId) setSelected(initialItemId);
  }, [initialItemId]);

  const pinnedIds = useMemo(() => pinned.map((p) => p.id), [pinned]);
  const togglePin = async (id: string) => {
    if (pinnedIds.includes(id)) {
      setPinned((prev) => prev.filter((p) => p.id !== id));
      return;
    }
    if (pinned.length >= MAX_COMPARE) {
      toast(t('Сравнить можно до {0} предметов', MAX_COMPARE), 'info');
      return;
    }
    const item = items?.find((i) => i.id === id) ?? (await attempt(() => api.dbGetItem(id)));
    if (item) setPinned((prev) => (prev.some((p) => p.id === id) ? prev : [...prev, item]));
  };

  const openSection = (id: string) => {
    setSection(id);
    setGroup('');
  };
  const groups = sections.find((s) => s.id === section)?.groups ?? [];

  return (
    <div className="stack">
      <div className="row nowrap">
        <div style={{ position: 'relative', flex: 1 }}>
          <Search size={18} color="var(--text-dim)" style={{ position: 'absolute', left: 14, top: 13 }} />
          <input
            className="pda-input"
            style={{ width: '100%', height: 44, paddingLeft: 42, background: 'var(--surface)' }}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t('Найти предмет')}
          />
        </div>
        <select
          className="pda-select"
          aria-label={t('Ранг')}
          style={{ height: 44, background: 'var(--surface)' }}
          value={rank}
          onChange={(e) => setRank(e.target.value)}
        >
          {RANKS.map((r) => (
            <option key={r.id} value={r.id}>
              {r.label}
            </option>
          ))}
        </select>
      </div>

      <div className="stack tight">
        <div className="chips">
          <button className={`chip ${section === ALL ? 'active' : ''}`} onClick={() => openSection(ALL)}>
            {t('Все')}
          </button>
          {sections.map((s) => (
            <button
              key={s.id}
              className={`chip ${section === s.id ? 'active' : ''}`}
              title={fmt(s.count)}
              onClick={() => openSection(s.id)}
            >
              {s.label}
            </button>
          ))}
        </div>
        {groups.length > 1 && (
          <div className="chips sub">
            {groups.map((g) => (
              <button
                key={g.id}
                className={`chip ${group === g.id ? 'active' : ''}`}
                onClick={() => setGroup(group === g.id ? '' : g.id)}
              >
                {g.label}
                <span className="dim">{fmt(g.count)}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start' }}>
        <div className="grow stack">
          {items?.length === 0 && (
            <div className="pda-panel">
              <Empty icon={PackageSearch}>{t('Ничего не нашлось. Попробуй другое название, раздел или ранг.')}</Empty>
            </div>
          )}
          <div className="item-grid">
            {items?.map((item) => {
              const isPinned = pinnedIds.includes(item.id);
              return (
                <div key={item.id} style={{ position: 'relative' }}>
                  <button
                    className={`item-card ${selected === item.id ? 'active' : ''}`}
                    style={{ width: '100%', height: '100%' }}
                    title={[item.name, item.primary_metric].filter(Boolean).join('\n')}
                    onClick={() => setSelected(item.id)}
                  >
                    <ItemIcon src={item.icon_url} category={item.category} rank={item.rank} size={100} />
                    <span className={`item-card-name rank-${item.rank}`}>{item.name}</span>
                  </button>
                  <button
                    className={`item-card-pin ${isPinned ? 'on' : ''}`}
                    title={isPinned ? t('Убрать из сравнения') : t('Сравнить')}
                    onClick={() => togglePin(item.id)}
                  >
                    <Pin size={15} />
                  </button>
                </div>
              );
            })}
          </div>
          {items && items.length >= limit && limit < MAX_SHOWN && (
            <button className="pda-btn" style={{ alignSelf: 'center' }} onClick={() => setLimit(limit + PAGE)}>
              {t('Показать ещё')}
            </button>
          )}
        </div>

        {selected && (
          <ItemDetails
            itemId={selected}
            grade={grade}
            pinned={pinnedIds.includes(selected)}
            onGrade={setGrade}
            onPin={togglePin}
            onOpen={setSelected}
            onClose={() => setSelected(null)}
          />
        )}
      </div>

      {pinned.length > 0 && (
        <div
          className="pda-panel row"
          style={{ position: 'sticky', bottom: 0, padding: 12, zIndex: 5, borderColor: 'var(--border-hover)' }}
        >
          {pinned.map((p) => (
            <button key={p.id} title={t('Убрать: {0}', p.name)} style={{ background: 'none', border: 'none' }} onClick={() => togglePin(p.id)}>
              <ItemIcon src={p.icon_url} category={p.category} rank={p.rank} size={56} />
            </button>
          ))}
          <span className="grow" />
          <button className="pda-btn ghost" onClick={() => setPinned([])}>
            {t('Сбросить')}
          </button>
          <button className="pda-btn primary" disabled={pinned.length < 2} onClick={() => setCompareOpen(true)}>
            <Scale size={17} />
            {pinned.length < 2 ? t('Добавь ещё один') : t('Сравнить')}
          </button>
        </div>
      )}
      {compareOpen && pinned.length > 1 && (
        <CompareModal ids={pinnedIds} initial={grade} onClose={() => setCompareOpen(false)} />
      )}
    </div>
  );
}
