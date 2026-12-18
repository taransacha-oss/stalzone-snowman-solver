import { useEffect, useRef, useState } from 'react';
import { PackageSearch, Plus, X } from 'lucide-react';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { ItemSummary } from '../types/ipc';
import { ItemIcon } from './ItemIcon';
import { Empty, Modal } from './ui';

type PickerItem = Pick<ItemSummary, 'id' | 'name' | 'rank' | 'icon_url' | 'category'> & { note?: string };

interface ItemPickerModalProps {
  title: string;
  /** Category prefix for a search in the EXBO base. */
  category?: string;
  /** Ready list to choose from instead of the base. */
  items?: PickerItem[];
  exclude?: (item: PickerItem) => boolean;
  selectedId?: string | null;
  allowNone?: string;
  onPick: (item: PickerItem | null) => void;
  onClose: () => void;
}

const normalize = (s: string) => s.toLowerCase().replace(/ё/g, 'е');

export function ItemPickerModal({
  title,
  category,
  items,
  exclude,
  selectedId,
  allowNone,
  onPick,
  onClose,
}: ItemPickerModalProps) {
  const [query, setQuery] = useState('');
  const [found, setFound] = useState<PickerItem[] | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  useEffect(() => {
    if (items) {
      const q = normalize(query.trim());
      setFound(q ? items.filter((i) => normalize(`${i.name} ${i.note ?? ''}`).includes(q)) : items);
      return;
    }
    let cancelled = false;
    api
      .dbSearchItems(query, category, undefined, 300)
      .then((res) => !cancelled && setFound(res))
      .catch(() => !cancelled && setFound([]));
    return () => {
      cancelled = true;
    };
  }, [query, category, items]);

  const visible = (found ?? []).filter((i) => !exclude?.(i)).slice(0, 240);
  const pick = (item: PickerItem | null) => {
    onPick(item);
    onClose();
  };

  return (
    <Modal title={title} width={860} onClose={onClose}>
      <div className="stack">
        <input
          ref={inputRef}
          className="pda-input"
          style={{ width: '100%', height: 44 }}
          placeholder={t('Название')}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && visible[0]) pick(visible[0]);
          }}
        />
        {found && visible.length === 0 && <Empty icon={PackageSearch}>{t('Ничего не нашлось')}</Empty>}
        <div className="item-grid" style={{ minHeight: 320, alignContent: 'start' }}>
          {allowNone && !query && (
            <button className="item-card" onClick={() => pick(null)}>
              <span className="item-icon" style={{ width: 88, height: 88 }}>
                <X size={34} strokeWidth={1.5} />
              </span>
              <span className="item-card-name">{allowNone}</span>
            </button>
          )}
          {visible.map((i) => (
            <button
              key={i.id}
              className={`item-card ${i.id === selectedId ? 'active' : ''}`}
              onClick={() => pick(i)}
            >
              <ItemIcon src={i.icon_url} category={i.category} rank={i.rank} size={88} />
              <span className={`item-card-name rank-${i.rank}`}>{i.name}</span>
              {i.note && <span className="small dim">{i.note}</span>}
            </button>
          ))}
        </div>
      </div>
    </Modal>
  );
}

interface ItemSlotProps extends Omit<ItemPickerModalProps, 'onClose' | 'selectedId'> {
  value: PickerItem | null;
  sub?: string;
  size?: number;
  emptyLabel?: string;
}

/** Large icon button that opens the picker. */
export function ItemSlot({ value, sub, size = 72, emptyLabel = t('Выбрать'), ...picker }: ItemSlotProps) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        className={`slot-button ${value ? '' : 'slot-empty'}`}
        style={{ minHeight: size + 22 }}
        onClick={() => setOpen(true)}
      >
        {value ? (
          <>
            <ItemIcon src={value.icon_url} category={value.category} rank={value.rank} size={size} />
            <span className="grow">
              <span className={`rank-${value.rank}`} style={{ display: 'block', fontWeight: 600, lineHeight: 1.25 }}>
                {value.name}
              </span>
              {sub && <span className="small dim">{sub}</span>}
            </span>
          </>
        ) : (
          <>
            <Plus size={18} />
            {emptyLabel}
          </>
        )}
      </button>
      {open && <ItemPickerModal {...picker} selectedId={value?.id} onClose={() => setOpen(false)} />}
    </>
  );
}

export type { PickerItem };
