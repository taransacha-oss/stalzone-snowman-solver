import { useEffect, useMemo, useState } from 'react';
import { Columns, Pin, Search, X } from 'lucide-react';
import { ItemIcon } from '../components/ItemIcon';
import { api } from '../lib/ipc';
import type { ItemDetail, ItemSummary } from '../types/ipc';

interface ItemsPageProps {
  initialItemId?: string | null;
}

const RANKS = [
  { id: 'all', label: 'Все ранги' },
  { id: 'LEGEND', label: 'Легендарный' },
  { id: 'MASTER', label: 'Мастер' },
  { id: 'VETERAN', label: 'Ветеран' },
  { id: 'STALKER', label: 'Сталкер' },
  { id: 'NEWBIE', label: 'Новичок' },
];

export function ItemsPage({ initialItemId }: ItemsPageProps) {
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('all');
  const [rank, setRank] = useState('all');
  const [categories, setCategories] = useState<Array<{ id: string; label: string; count: number }>>([]);
  const [items, setItems] = useState<ItemSummary[]>([]);
  const [selected, setSelected] = useState<ItemDetail | null>(null);
  const [pinned, setPinned] = useState<ItemDetail[]>([]);
  const [compareOpen, setCompareOpen] = useState(false);

  useEffect(() => {
    api.dbListCategories().then(setCategories);
  }, []);

  useEffect(() => {
    let cancelled = false;
    api.dbSearchItems(query, category, rank, 80).then((res) => {
      if (!cancelled) {
        setItems(res);
        if (!selected && res.length > 0 && !initialItemId) {
          api.dbGetItem(res[0].id).then((d) => {
            if (!cancelled && d) setSelected(d);
          });
        }
      }
    });
    return () => {
      cancelled = true;
    };
  }, [query, category, rank]);

  useEffect(() => {
    if (initialItemId) {
      api.dbGetItem(initialItemId).then((d) => {
        if (d) setSelected(d);
      });
    }
  }, [initialItemId]);

  const togglePin = async (id: string) => {
    const exists = pinned.some((p) => p.id === id);
    if (exists) {
      setPinned((prev) => prev.filter((p) => p.id !== id));
      return;
    }
    if (pinned.length >= 4) return;
    const detail = selected?.id === id ? selected : await api.dbGetItem(id);
    if (detail) setPinned((prev) => [...prev, detail]);
  };

  const compareKeys = useMemo(() => {
    const map = new Map<string, string>();
    for (const item of pinned) {
      for (const s of item.stats) {
        if (typeof s.numeric === 'number') map.set(s.key, s.label);
      }
    }
    return Array.from(map.entries());
  }, [pinned]);

  return (
    <div className="stack">
      {/* Search & Filters */}
      <div className="pda-panel row" style={{ padding: '10px 14px' }}>
        <div style={{ position: 'relative', flex: 1, minWidth: 220 }}>
          <Search
            size={14}
            strokeWidth={1.6}
            style={{ position: 'absolute', left: 9, top: 8, color: 'var(--text-dim)' }}
          />
          <input
            className="pda-input"
            style={{ width: '100%', paddingLeft: 30 }}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Поиск по 2 415 предметам EXBO (АК-15, Центурион, Призма...)"
          />
        </div>

        <select className="pda-select" value={category} onChange={(e) => setCategory(e.target.value)}>
          {categories.map((c) => (
            <option key={c.id} value={c.id}>
              {c.label} ({c.count})
            </option>
          ))}
        </select>

        <select className="pda-select" value={rank} onChange={(e) => setRank(e.target.value)}>
          {RANKS.map((r) => (
            <option key={r.id} value={r.id}>
              {r.label}
            </option>
          ))}
        </select>

        <button
          className={`pda-btn ${pinned.length >= 2 ? 'primary' : ''}`}
          disabled={pinned.length < 2}
          onClick={() => setCompareOpen((v) => !v)}
        >
          <Columns size={14} strokeWidth={1.6} />
          Сравнить ({pinned.length}/4)
        </button>
      </div>

      {/* Side-by-side comparison drawer */}
      {compareOpen && pinned.length >= 2 && (
        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">Сравнение предметов ({pinned.length})</span>
            <div className="row">
              <button className="pda-btn sm" onClick={() => setPinned([])}>
                Очистить закреплённые
              </button>
              <button className="pda-btn icon-only sm" onClick={() => setCompareOpen(false)}>
                <X size={14} strokeWidth={1.6} />
              </button>
            </div>
          </div>
          <div className="pda-table-wrap">
            <table className="pda-table">
              <thead>
                <tr>
                  <th>Параметр</th>
                  {pinned.map((p) => (
                    <th key={p.id} className={`rank-${p.rank}`}>
                      {p.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {compareKeys.map(([key, label]) => {
                  const lowerIsBetter = ['recoil', 'spread', 'reload', 'weight'].includes(key);
                  const nums = pinned
                    .map((p) => p.stats.find((s) => s.key === key)?.numeric)
                    .filter((n): n is number => typeof n === 'number');
                  const best = nums.length ? (lowerIsBetter ? Math.min(...nums) : Math.max(...nums)) : undefined;
                  const worst = nums.length > 1 ? (lowerIsBetter ? Math.max(...nums) : Math.min(...nums)) : undefined;

                  return (
                    <tr key={key}>
                      <td style={{ color: 'var(--text-muted)' }}>{label}</td>
                      {pinned.map((p) => {
                        const st = p.stats.find((s) => s.key === key);
                        const isBest = st?.numeric !== undefined && st.numeric === best && best !== worst;
                        const isWorst = st?.numeric !== undefined && st.numeric === worst && best !== worst;
                        return (
                          <td
                            key={p.id}
                            className="mono"
                            style={{
                              fontWeight: isBest ? 700 : 400,
                              color: isBest ? 'var(--ok)' : isWorst ? 'var(--danger)' : 'var(--text)',
                            }}
                          >
                            {st?.value ?? '—'}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Catalog Grid + Detail Drawer */}
      <div className="split-main-side">
        <div className="pda-panel" style={{ padding: 8 }}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4, maxHeight: 540, overflowY: 'auto' }}>
            {items.map((item) => {
              const isSelected = selected?.id === item.id;
              const isPinned = pinned.some((p) => p.id === item.id);
              return (
                <div
                  key={item.id}
                  className={`row-between rank-border-${item.rank}`}
                  onClick={() => api.dbGetItem(item.id).then((d) => d && setSelected(d))}
                  style={{
                    padding: '7px 10px',
                    borderRadius: 'var(--radius)',
                    background: isSelected ? 'var(--accent-dim)' : 'var(--bg)',
                    border: isSelected ? '1px solid var(--accent-border)' : '1px solid var(--border)',
                    cursor: 'pointer',
                  }}
                >
                  <div className="row" style={{ minWidth: 0 }}>
                    <ItemIcon src={item.icon_url} category={item.category} size={32} />
                    <div style={{ minWidth: 0 }}>
                      <div className={`rank-${item.rank}`} style={{ fontWeight: 600, fontSize: 12.5 }}>
                        {item.name}
                      </div>
                      <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        {item.category_label}
                        {item.primary_metric ? ` · ${item.primary_metric}` : ''}
                      </div>
                    </div>
                  </div>
                  <button
                    className={`pda-btn sm ${isPinned ? 'accent' : ''}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      togglePin(item.id);
                    }}
                    title="Закрепить для сравнения"
                  >
                    <Pin size={12} strokeWidth={1.6} />
                    {isPinned ? 'В сравн.' : 'Сравнить'}
                  </button>
                </div>
              );
            })}
            {items.length === 0 && (
              <div style={{ padding: 28, textAlign: 'center', color: 'var(--text-muted)' }}>
                Предметы по фильтру не найдены
              </div>
            )}
          </div>
        </div>

        {/* Item Detail Drawer */}
        <div className="pda-panel stack">
          {selected ? (
            <>
              <div className="row-between">
                <div className="row">
                  <ItemIcon src={selected.icon_url} category={selected.category} size={44} />
                  <div>
                    <div className={`rank-${selected.rank}`} style={{ fontSize: 15, fontWeight: 700 }}>
                      {selected.name}
                    </div>
                    <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                      {selected.category_label} · <span className="mono">{selected.id}</span>
                    </div>
                  </div>
                </div>
                <button className="pda-btn sm accent" onClick={() => togglePin(selected.id)}>
                  <Pin size={12} strokeWidth={1.6} />
                  {pinned.some((p) => p.id === selected.id) ? 'Убрать' : 'В сравнение'}
                </button>
              </div>

              {selected.description && (
                <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.5 }}>{selected.description}</div>
              )}

              <div className="pda-table-wrap">
                <table className="pda-table">
                  <thead>
                    <tr>
                      <th>Характеристика</th>
                      <th style={{ textAlign: 'right' }}>Значение</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selected.stats.map((st) => (
                      <tr key={st.key}>
                        <td style={{ color: 'var(--text-muted)' }}>{st.label}</td>
                        <td className="mono" style={{ textAlign: 'right', fontWeight: 600 }}>
                          {st.value}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <div style={{ padding: 28, textAlign: 'center', color: 'var(--text-muted)' }}>
              Выберите предмет из списка слева для просмотра характеристик
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
