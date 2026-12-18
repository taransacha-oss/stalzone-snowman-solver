import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Database, Search, X } from 'lucide-react';
import { api } from '../lib/ipc';
import { NAV_ITEMS } from '../lib/nav';
import type { ItemSummary, RouteId } from '../types/ipc';

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (route: RouteId, itemId?: string) => void;
}

export function CommandPalette({ open, onClose, onNavigate }: CommandPaletteProps) {
  const [query, setQuery] = useState('');
  const [items, setItems] = useState<ItemSummary[]>([]);
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setActiveIndex(0);
    setTimeout(() => inputRef.current?.focus(), 20);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    api
      .dbSearchItems(query, undefined, undefined, 10)
      .then((res) => {
        if (!cancelled) setItems(res);
      })
      .catch(() => {
        if (!cancelled) setItems([]);
      });
    return () => {
      cancelled = true;
    };
  }, [open, query]);

  const matchedScreens = useMemo(() => {
    const q = query.trim().toLowerCase().replace(/ё/g, 'е');
    if (!q) return NAV_ITEMS.slice(0, 8);
    return NAV_ITEMS.filter((n) => {
      const hay = `${n.label} ${n.shortTitle} ${n.subtitle} ${n.keywords.join(' ')}`
        .toLowerCase()
        .replace(/ё/g, 'е');
      return hay.includes(q);
    }).slice(0, 8);
  }, [query]);

  const entries = useMemo(() => {
    const list: Array<
      | { kind: 'screen'; id: RouteId; title: string; sub: string; badge?: string }
      | { kind: 'item'; item: ItemSummary }
    > = [];
    for (const sc of matchedScreens) {
      list.push({ kind: 'screen', id: sc.id, title: sc.shortTitle, sub: sc.subtitle, badge: sc.badge });
    }
    for (const it of items) {
      list.push({ kind: 'item', item: it });
    }
    return list;
  }, [matchedScreens, items]);

  useEffect(() => {
    setActiveIndex(0);
  }, [query, entries.length]);

  if (!open) return null;

  const selectEntry = (idx: number) => {
    const entry = entries[idx];
    if (!entry) return;
    if (entry.kind === 'screen') {
      onNavigate(entry.id);
    } else {
      onNavigate('items', entry.item.id);
    }
    onClose();
  };

  return (
    <div
      className="pda-modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="pda-modal"
        style={{ maxWidth: 660, maxHeight: '78vh' }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.preventDefault();
            onClose();
          } else if (e.key === 'ArrowDown') {
            e.preventDefault();
            setActiveIndex((i) => Math.min(Math.max(0, entries.length - 1), i + 1));
          } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            setActiveIndex((i) => Math.max(0, i - 1));
          } else if (e.key === 'Enter') {
            e.preventDefault();
            selectEntry(activeIndex);
          }
        }}
      >
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            padding: '10px 14px',
            borderBottom: '1px solid var(--border)',
            background: 'var(--surface-2)',
          }}
        >
          <Search size={16} strokeWidth={1.6} style={{ color: 'var(--accent)' }} />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Поиск по 2 415 предметам EXBO и 18 модулям КПК..."
            style={{
              flex: 1,
              background: 'transparent',
              border: 'none',
              outline: 'none',
              color: 'var(--text)',
              fontSize: 13.5,
            }}
          />
          <span className="pda-kbd">ESC</span>
          <button className="pda-btn icon-only sm" onClick={onClose} title="Закрыть">
            <X size={14} strokeWidth={1.6} />
          </button>
        </div>

        <div style={{ overflowY: 'auto', padding: 8, maxHeight: 460 }}>
          {entries.length === 0 ? (
            <div style={{ padding: 28, textAlign: 'center', color: 'var(--text-muted)' }}>
              Совпадений не найдено
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
              {entries.map((entry, idx) => {
                const isActive = idx === activeIndex;
                if (entry.kind === 'screen') {
                  return (
                    <button
                      key={`sc_${entry.id}`}
                      onMouseEnter={() => setActiveIndex(idx)}
                      onClick={() => selectEntry(idx)}
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        justifyContent: 'space-between',
                        gap: 10,
                        padding: '8px 10px',
                        textAlign: 'left',
                        background: isActive ? 'var(--accent-dim)' : 'transparent',
                        border: isActive ? '1px solid var(--accent-border)' : '1px solid transparent',
                        borderRadius: 'var(--radius)',
                        color: 'var(--text)',
                        cursor: 'pointer',
                      }}
                    >
                      <div style={{ minWidth: 0 }}>
                        <div style={{ fontSize: 12.5, fontWeight: 600 }}>{entry.title}</div>
                        <div style={{ fontSize: 11, color: 'var(--text-muted)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          {entry.sub}
                        </div>
                      </div>
                      <div className="row" style={{ flexShrink: 0 }}>
                        {entry.badge && <span className="pda-kbd">{entry.badge}</span>}
                        <span className="pda-tag">Экран</span>
                        <ArrowRight size={13} strokeWidth={1.6} style={{ color: 'var(--text-dim)' }} />
                      </div>
                    </button>
                  );
                }
                const it = entry.item;
                return (
                  <button
                    key={`it_${it.id}`}
                    onMouseEnter={() => setActiveIndex(idx)}
                    onClick={() => selectEntry(idx)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      gap: 10,
                      padding: '8px 10px',
                      textAlign: 'left',
                      background: isActive ? 'var(--accent-dim)' : 'transparent',
                      border: isActive ? '1px solid var(--accent-border)' : '1px solid transparent',
                      borderRadius: 'var(--radius)',
                      color: 'var(--text)',
                      cursor: 'pointer',
                    }}
                  >
                    <div className="row" style={{ minWidth: 0 }}>
                      <Database size={14} strokeWidth={1.6} style={{ color: 'var(--gold)', flexShrink: 0 }} />
                      <div style={{ minWidth: 0 }}>
                        <div className={`rank-${it.rank}`} style={{ fontSize: 12.5, fontWeight: 600 }}>
                          {it.name}
                        </div>
                        <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                          {it.category_label}
                          {it.primary_metric ? ` · ${it.primary_metric}` : ''}
                        </div>
                      </div>
                    </div>
                    <span className="pda-tag gold">EXBO</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>

        <div
          style={{
            padding: '7px 14px',
            borderTop: '1px solid var(--border)',
            background: 'var(--surface-2)',
            display: 'flex',
            justifyContent: 'space-between',
            fontSize: 11,
            color: 'var(--text-dim)',
          }}
        >
          <span>Навигация: стрелки вверх/вниз · Enter — открыть</span>
          <span className="mono">STALZONE EXBO DB · 2 415</span>
        </div>
      </div>
    </div>
  );
}
