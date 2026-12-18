import { useEffect, useMemo, useRef, useState } from 'react';
import { Search } from 'lucide-react';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import { ALL_SECTIONS } from '../lib/nav';
import type { ItemSummary, RouteId } from '../types/ipc';
import { ItemIcon } from './ItemIcon';

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (route: RouteId, itemId?: string) => void;
}

const normalize = (s: string) => s.trim().toLowerCase().replace(/ё/g, 'е');
const SCREENS = ALL_SECTIONS.flatMap((s) => s.routes.map((r) => ({ ...r, section: s })));

export function CommandPalette({ open, onClose, onNavigate }: CommandPaletteProps) {
  const [query, setQuery] = useState('');
  const [items, setItems] = useState<ItemSummary[]>([]);
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    inputRef.current?.focus();
  }, [open]);

  useEffect(() => {
    setActive(0);
    if (!open || !query.trim()) {
      setItems([]);
      return;
    }
    let cancelled = false;
    api
      .dbSearchItems(query, undefined, undefined, 12)
      .then((res) => !cancelled && setItems(res))
      .catch(() => !cancelled && setItems([]));
    return () => {
      cancelled = true;
    };
  }, [open, query]);

  const screens = useMemo(() => {
    const q = normalize(query);
    if (!q) return SCREENS;
    return SCREENS.filter((s) => normalize(`${s.label} ${s.section.label} ${s.keywords}`).includes(q)).slice(0, 5);
  }, [query]);

  if (!open) return null;

  const total = screens.length + items.length;
  const select = (idx: number) => {
    if (idx < screens.length) onNavigate(screens[idx].id);
    else if (items[idx - screens.length]) onNavigate('items', items[idx - screens.length].id);
    else return;
    onClose();
  };

  return (
    <div
      className="pda-modal-backdrop"
      style={{ alignItems: 'flex-start', paddingTop: '11vh' }}
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="pda-modal"
        role="dialog"
        aria-label={t('Поиск')}
        style={{ maxWidth: 620, maxHeight: '74vh' }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') onClose();
          else if (e.key === 'ArrowDown') setActive((i) => Math.min(total - 1, i + 1));
          else if (e.key === 'ArrowUp') setActive((i) => Math.max(0, i - 1));
          else if (e.key === 'Enter') select(active);
          else return;
          e.preventDefault();
        }}
      >
        <div className="row nowrap" style={{ padding: '16px 20px', gap: 14 }}>
          <Search size={21} color="var(--accent)" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t('Предмет или раздел')}
            style={{ flex: 1, background: 'none', border: 'none', outline: 'none', fontSize: 17 }}
          />
          <span className="pda-kbd">Esc</span>
        </div>

        <div style={{ overflowY: 'auto', padding: '0 10px 10px' }}>
          {total === 0 && <div className="empty">{t('Ничего не нашлось')}</div>}
          {screens.map((s, idx) => (
            <button
              key={s.id}
              className={`tile ${idx === active ? 'active' : ''}`}
              style={idx === active ? undefined : { background: 'none' }}
              onMouseEnter={() => setActive(idx)}
              onClick={() => select(idx)}
            >
              <s.section.icon size={20} color="var(--text-muted)" />
              <span className="grow">{s.label}</span>
              {s.section.label !== s.label && <span className="small dim">{s.section.label}</span>}
            </button>
          ))}
          {items.map((it, i) => {
            const idx = screens.length + i;
            return (
              <button
                key={it.id}
                className={`tile ${idx === active ? 'active' : ''}`}
                style={idx === active ? undefined : { background: 'none' }}
                onMouseEnter={() => setActive(idx)}
                onClick={() => select(idx)}
              >
                <ItemIcon src={it.icon_url} category={it.category} rank={it.rank} size={52} />
                <span className="grow">
                  <span className={`rank-${it.rank}`} style={{ display: 'block', fontWeight: 600 }}>
                    {it.name}
                  </span>
                  <span className="small dim">{it.primary_metric || it.category_label}</span>
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
