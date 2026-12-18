import { useEffect, useState } from 'react';
import { Download, Save, Search, Trash2, X } from 'lucide-react';
import { ItemIcon } from '../components/ItemIcon';
import { api } from '../lib/ipc';
import type { ItemSummary, TierList } from '../types/ipc';

type TierKey = 'S' | 'A' | 'B' | 'C' | 'D';
const TIER_KEYS: TierKey[] = ['S', 'A', 'B', 'C', 'D'];
const TIER_COLORS: Record<TierKey, string> = {
  S: '#d99a2b',
  A: '#4d88c4',
  B: '#3ca374',
  C: '#8592a6',
  D: '#c84b4b',
};

export function TierListPage() {
  const [saved, setSaved] = useState<TierList[]>([]);
  const [current, setCurrent] = useState<TierList>({
    id: 'tl_custom_1',
    name: 'Мой тир-лист снаряжения',
    updated_at: '',
    tiers: { S: [], A: [], B: [], C: [], D: [] },
  });
  const [query, setQuery] = useState('');
  const [pool, setPool] = useState<ItemSummary[]>([]);
  const [notice, setNotice] = useState('');

  useEffect(() => {
    api.listTierLists().then((list) => {
      setSaved(list);
      if (list.length > 0) setCurrent(list[0]);
    });
  }, []);

  useEffect(() => {
    api.dbSearchItems(query, undefined, undefined, 24).then(setPool);
  }, [query]);

  const assignToTier = (tier: TierKey, item: ItemSummary) => {
    setCurrent((prev) => {
      const next: Record<TierKey, ItemSummary[]> = { S: [], A: [], B: [], C: [], D: [] };
      for (const k of TIER_KEYS) {
        next[k] = prev.tiers[k].filter((x) => x.id !== item.id);
      }
      next[tier] = [...next[tier], item];
      return { ...prev, tiers: next };
    });
  };

  const removeFromTier = (tier: TierKey, id: string) => {
    setCurrent((prev) => ({
      ...prev,
      tiers: { ...prev.tiers, [tier]: prev.tiers[tier].filter((x) => x.id !== id) },
    }));
  };

  const handleSave = async () => {
    const updated: TierList = {
      ...current,
      updated_at: new Date().toISOString().replace('T', ' ').slice(0, 16),
    };
    await api.saveTierList(updated);
    setSaved(await api.listTierLists());
    setNotice('Тир-лист сохранён локально');
  };

  const exportPng = () => {
    const canvas = document.createElement('canvas');
    const rowH = 74;
    canvas.width = 960;
    canvas.height = 68 + TIER_KEYS.length * rowH;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.fillStyle = '#0d1117';
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = '#e6ecf5';
    ctx.font = 'bold 20px Segoe UI, sans-serif';
    ctx.fillText(`STALZONE MASTER — ${current.name}`, 20, 40);

    TIER_KEYS.forEach((tier, idx) => {
      const y = 60 + idx * rowH;
      ctx.fillStyle = '#141923';
      ctx.fillRect(20, y, 920, rowH - 8);
      ctx.fillStyle = TIER_COLORS[tier];
      ctx.fillRect(20, y, 54, rowH - 8);
      ctx.fillStyle = '#0d1117';
      ctx.font = 'bold 24px monospace';
      ctx.fillText(tier, 39, y + 41);

      let x = 86;
      ctx.font = '13px Segoe UI, sans-serif';
      for (const item of current.tiers[tier]) {
        const label = item.name.slice(0, 18);
        const w = Math.max(104, ctx.measureText(label).width + 22);
        if (x + w > 930) break;
        ctx.fillStyle = '#1a2130';
        ctx.fillRect(x, y + 12, w, 42);
        ctx.strokeStyle = '#34435c';
        ctx.strokeRect(x, y + 12, w, 42);
        ctx.fillStyle = '#e6ecf5';
        ctx.fillText(label, x + 10, y + 37);
        x += w + 8;
      }
    });

    const a = document.createElement('a');
    a.href = canvas.toDataURL('image/png');
    a.download = `${current.id}.png`;
    a.click();
    setNotice('PNG экспортирован');
  };

  return (
    <div className="stack">
      <div className="pda-panel row-between">
        <div className="row">
          <input
            className="pda-input"
            style={{ width: 250 }}
            value={current.name}
            onChange={(e) => setCurrent({ ...current, name: e.target.value })}
          />
          {saved.length > 0 && (
            <select
              className="pda-select"
              value={current.id}
              onChange={(e) => {
                const f = saved.find((x) => x.id === e.target.value);
                if (f) setCurrent(f);
              }}
            >
              {saved.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          )}
        </div>
        <div className="row">
          {notice && <span className="pda-tag ok">{notice}</span>}
          <button className="pda-btn sm" onClick={handleSave}>
            <Save size={13} strokeWidth={1.6} />
            Сохранить
          </button>
          <button className="pda-btn sm primary" onClick={exportPng}>
            <Download size={13} strokeWidth={1.7} />
            Экспорт PNG
          </button>
          <button
            className="pda-btn sm danger"
            onClick={async () => {
              await api.deleteTierList(current.id);
              setCurrent({
                id: `tl_${Date.now()}`,
                name: 'Новый тир-лист',
                updated_at: '',
                tiers: { S: [], A: [], B: [], C: [], D: [] },
              });
              setSaved(await api.listTierLists());
            }}
          >
            <Trash2 size={13} strokeWidth={1.6} />
          </button>
        </div>
      </div>

      {/* Tier Rows */}
      <div className="pda-panel stack" style={{ gap: 6 }}>
        {TIER_KEYS.map((tier) => (
          <div
            key={tier}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const raw = e.dataTransfer.getData('application/json');
              if (raw) {
                try {
                  assignToTier(tier, JSON.parse(raw) as ItemSummary);
                } catch {
                  // ignore
                }
              }
            }}
            style={{
              display: 'flex',
              minHeight: 58,
              background: 'var(--bg)',
              border: '1px solid var(--border)',
              borderRadius: 'var(--radius)',
              overflow: 'hidden',
            }}
          >
            <div
              className="mono"
              style={{
                width: 48,
                minWidth: 48,
                background: TIER_COLORS[tier],
                color: '#0d1117',
                fontWeight: 800,
                fontSize: 18,
                display: 'grid',
                placeItems: 'center',
              }}
            >
              {tier}
            </div>
            <div className="row" style={{ padding: 7, flex: 1 }}>
              {current.tiers[tier].map((it) => (
                <div
                  key={it.id}
                  draggable
                  onDragStart={(e) => e.dataTransfer.setData('application/json', JSON.stringify(it))}
                  className="row"
                  style={{
                    padding: '4px 8px',
                    background: 'var(--surface-2)',
                    border: '1px solid var(--border-hover)',
                    borderRadius: 'var(--radius)',
                    cursor: 'grab',
                  }}
                >
                  <ItemIcon src={it.icon_url} category={it.category} size={22} />
                  <span className={`rank-${it.rank}`} style={{ fontSize: 12, fontWeight: 600 }}>
                    {it.name}
                  </span>
                  <button
                    onClick={() => removeFromTier(tier, it.id)}
                    style={{ background: 'none', border: 'none', color: 'var(--text-dim)', cursor: 'pointer', display: 'grid' }}
                  >
                    <X size={12} strokeWidth={1.7} />
                  </button>
                </div>
              ))}
              {current.tiers[tier].length === 0 && (
                <span style={{ fontSize: 11.5, color: 'var(--text-dim)' }}>
                  Перетащите предмет сюда или выберите ниже
                </span>
              )}
            </div>
          </div>
        ))}
      </div>

      {/* Item Pool */}
      <div className="pda-panel stack">
        <div className="row-between">
          <span className="pda-panel-title">Пул предметов EXBO (перетащите или нажмите букву тира)</span>
          <div style={{ position: 'relative', width: 260 }}>
            <Search size={13} strokeWidth={1.6} style={{ position: 'absolute', left: 9, top: 8, color: 'var(--text-dim)' }} />
            <input
              className="pda-input"
              style={{ width: '100%', paddingLeft: 28 }}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Фильтр предметов..."
            />
          </div>
        </div>

        <div className="grid-3" style={{ gap: 7 }}>
          {pool.map((item) => (
            <div
              key={item.id}
              draggable
              onDragStart={(e) => e.dataTransfer.setData('application/json', JSON.stringify(item))}
              className="row-between"
              style={{
                padding: '6px 8px',
                background: 'var(--bg)',
                border: '1px solid var(--border)',
                borderRadius: 'var(--radius)',
                cursor: 'grab',
              }}
            >
              <div className="row" style={{ minWidth: 0 }}>
                <ItemIcon src={item.icon_url} category={item.category} size={24} />
                <span className={`rank-${item.rank}`} style={{ fontSize: 12, fontWeight: 600, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                  {item.name}
                </span>
              </div>
              <div className="row" style={{ gap: 2, flexShrink: 0 }}>
                {TIER_KEYS.map((t) => (
                  <button
                    key={t}
                    className="pda-btn sm mono"
                    style={{ padding: '0 5px', height: 22, fontSize: 10.5 }}
                    onClick={() => assignToTier(t, item)}
                  >
                    {t}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
