import { useEffect, useState } from 'react';
import { Download, Plus, Save, Search, Trash2 } from 'lucide-react';
import { ItemIcon } from '../components/ItemIcon';
import { attempt, ConfirmButton, toast } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { ItemSummary, TierList } from '../types/ipc';

type TierKey = 'S' | 'A' | 'B' | 'C' | 'D';
const TIERS: Array<{ key: TierKey; color: string }> = [
  { key: 'S', color: '#ff8d42' },
  { key: 'A', color: '#f0bf4c' },
  { key: 'B', color: '#4fc38d' },
  { key: 'C', color: '#6fb7dc' },
  { key: 'D', color: '#8894a0' },
];
const CATEGORIES = [
  { id: 'weapon', label: t('Оружие') },
  { id: 'armor', label: t('Броня') },
  { id: 'artefact', label: t('Артефакты') },
  { id: 'containers', label: t('Контейнеры') },
  { id: '', label: t('Всё') },
];

const emptyList = (): TierList => ({
  id: `tl_${Date.now()}`,
  name: t('Новый тир-лист'),
  updated_at: '',
  tiers: { S: [], A: [], B: [], C: [], D: [] },
});

const loadImage = (src: string) =>
  new Promise<HTMLImageElement | null>((resolve) => {
    if (!src) return resolve(null);
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = src;
  });

async function drawPng(list: TierList): Promise<Blob | null> {
  const CELL = 112;
  const GAP = 8;
  const LABEL = 88;
  const PER_ROW = 9;
  const rows = TIERS.map((t) => Math.max(1, Math.ceil(list.tiers[t.key].length / PER_ROW)));
  const rowHeight = (n: number) => n * (CELL + GAP) + GAP;

  const canvas = document.createElement('canvas');
  canvas.width = 32 * 2 + LABEL + PER_ROW * (CELL + GAP) + GAP;
  canvas.height = 96 + rows.reduce((h, n) => h + rowHeight(n) + GAP, 0) + 24;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;

  const font = (size: number, weight: number) => `${weight} ${size}px 'Onest Variable', 'Segoe UI', sans-serif`;
  ctx.fillStyle = '#0a0d10';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#f0f3f5';
  ctx.font = font(32, 650);
  ctx.fillText(list.name, 32, 62, canvas.width - 64);

  let y = 96;
  for (const [i, tier] of TIERS.entries()) {
    const h = rowHeight(rows[i]);
    ctx.fillStyle = '#11151a';
    ctx.beginPath();
    ctx.roundRect(32, y, canvas.width - 64, h, 14);
    ctx.fill();
    ctx.fillStyle = tier.color;
    ctx.beginPath();
    ctx.roundRect(32, y, LABEL, h, [14, 0, 0, 14]);
    ctx.fill();
    ctx.fillStyle = '#0a0d10';
    ctx.font = font(40, 750);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(tier.key, 32 + LABEL / 2, y + h / 2);

    const items = list.tiers[tier.key];
    const images = await Promise.all(items.map((it) => loadImage(it.icon_url)));
    items.forEach((it, k) => {
      const x = 32 + LABEL + GAP + (k % PER_ROW) * (CELL + GAP);
      const top = y + GAP + Math.floor(k / PER_ROW) * (CELL + GAP);
      ctx.fillStyle = '#222932';
      ctx.beginPath();
      ctx.roundRect(x, top, CELL, CELL, 12);
      ctx.fill();
      const img = images[k];
      if (img) {
        const scale = Math.min((CELL - 10) / img.width, (CELL - 30) / img.height);
        ctx.drawImage(img, x + (CELL - img.width * scale) / 2, top + 4 + (CELL - 30 - img.height * scale) / 2, img.width * scale, img.height * scale);
      }
      ctx.fillStyle = '#c6ced6';
      ctx.font = font(12, 550);
      ctx.fillText(it.name, x + CELL / 2, top + CELL - 13, CELL - 10);
    });
    ctx.textAlign = 'left';
    ctx.textBaseline = 'alphabetic';
    y += h + GAP;
  }
  return new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
}

export function TierListPage() {
  const [saved, setSaved] = useState<TierList[]>([]);
  const [current, setCurrent] = useState<TierList>(emptyList);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('weapon');
  const [pool, setPool] = useState<ItemSummary[]>([]);
  const [target, setTarget] = useState<TierKey>('S');
  const [over, setOver] = useState<TierKey | null>(null);

  useEffect(() => {
    attempt(() => api.listTierLists()).then((list) => {
      if (!list) return;
      setSaved(list);
      if (list[0]) setCurrent(list[0]);
    });
  }, []);

  useEffect(() => {
    let cancelled = false;
    attempt(() => api.dbSearchItems(query, category || undefined, undefined, 120)).then((r) => !cancelled && r && setPool(r));
    return () => {
      cancelled = true;
    };
  }, [query, category]);

  const place = (tier: TierKey | null, item: ItemSummary) =>
    setCurrent((prev) => {
      const tiers = Object.fromEntries(
        TIERS.map(({ key }) => [key, prev.tiers[key].filter((x) => x.id !== item.id)]),
      ) as TierList['tiers'];
      if (tier) tiers[tier] = [...tiers[tier], item];
      return { ...prev, tiers };
    });

  const used = new Set(TIERS.flatMap((t) => current.tiers[t.key].map((i) => i.id)));

  const save = async () => {
    const done = await attempt(() => api.saveTierList(current));
    if (!done) return;
    setSaved((await attempt(() => api.listTierLists())) ?? []);
    toast(t('Сохранено'));
  };

  const exportPng = async () => {
    const blob = await drawPng(current).catch(() => null);
    if (!blob) {
      toast(t('Не получилось сделать картинку'), 'danger');
      return;
    }
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${current.name.replace(/[\\/:*?"<>|]/g, '_') || 'tier-list'}.png`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
  };

  const drag = (item: ItemSummary) => ({
    draggable: true,
    onDragStart: (e: React.DragEvent) => e.dataTransfer.setData('application/json', JSON.stringify(item)),
  });

  return (
    <div className="stack">
      <div className="row">
        <input
          className="pda-input"
          style={{ width: 280, background: 'var(--surface)' }}
          aria-label={t('Название тир-листа')}
          value={current.name}
          onChange={(e) => setCurrent({ ...current, name: e.target.value })}
        />
        {saved.length > 1 && (
          <select
            className="pda-select"
            style={{ background: 'var(--surface)' }}
            aria-label={t('Открыть сохранённый')}
            value={saved.some((t) => t.id === current.id) ? current.id : ''}
            onChange={(e) => {
              const found = saved.find((x) => x.id === e.target.value);
              if (found) setCurrent(found);
            }}
          >
            <option value="" disabled>
              {t('Открыть')}
            </option>
            {saved.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>
        )}
        <span className="grow" />
        <button className="pda-btn ghost icon-only" title={t('Новый тир-лист')} onClick={() => setCurrent(emptyList())}>
          <Plus size={18} />
        </button>
        <ConfirmButton
          icon={Trash2}
          onConfirm={async () => {
            await attempt(() => api.deleteTierList(current.id));
            const rest = (await attempt(() => api.listTierLists())) ?? [];
            setSaved(rest);
            setCurrent(rest[0] ?? emptyList());
          }}
        />
        <button className="pda-btn" onClick={exportPng}>
          <Download size={16} />
          {t('Картинка')}
        </button>
        <button className="pda-btn primary" onClick={save}>
          <Save size={16} />
          {t('Сохранить')}
        </button>
      </div>

      <div className="stack tight">
        {TIERS.map(({ key, color }) => (
          <div
            key={key}
            onDragOver={(e) => {
              e.preventDefault();
              setOver(key);
            }}
            onDragLeave={() => setOver(null)}
            onDrop={(e) => {
              e.preventDefault();
              setOver(null);
              const raw = e.dataTransfer.getData('application/json');
              if (raw) place(key, JSON.parse(raw) as ItemSummary);
            }}
            style={{
              display: 'flex',
              minHeight: 96,
              background: 'var(--surface)',
              border: `1px solid ${over === key ? color : 'var(--border)'}`,
              borderRadius: 14,
              overflow: 'hidden',
            }}
          >
            <button
              title={t('Добавлять в {0}', key)}
              onClick={() => setTarget(key)}
              style={{
                width: 72,
                flexShrink: 0,
                border: 'none',
                background: color,
                color: '#0a0d10',
                fontWeight: 750,
                fontSize: 30,
                opacity: target === key ? 1 : 0.62,
              }}
            >
              {key}
            </button>
            <div className="row" style={{ padding: 8, gap: 8, alignContent: 'center' }}>
              {current.tiers[key].map((it) => (
                <button
                  key={it.id}
                  {...drag(it)}
                  title={t('{0}\nНажми, чтобы убрать', it.name)}
                  style={{ background: 'none', border: 'none', cursor: 'grab' }}
                  onClick={() => place(null, it)}
                >
                  <ItemIcon src={it.icon_url} category={it.category} rank={it.rank} size={80} />
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>

      <div className="pda-panel stack">
        <div className="row">
          <div style={{ position: 'relative', width: 260 }}>
            <Search size={17} color="var(--text-dim)" style={{ position: 'absolute', left: 13, top: 11 }} />
            <input
              className="pda-input"
              style={{ width: '100%', paddingLeft: 39 }}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('Найти предмет')}
            />
          </div>
          <div className="chips">
            {CATEGORIES.map((c) => (
              <button key={c.id} className={`chip ${category === c.id ? 'active' : ''}`} onClick={() => setCategory(c.id)}>
                {c.label}
              </button>
            ))}
          </div>
          <span className="grow" />
          <span className="small dim">
            {t('Нажми, чтобы добавить в')} <b style={{ color: TIERS.find((t) => t.key === target)?.color }}>{target}</b>{t(', или перетащи')}
          </span>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(84px, 1fr))', gap: 10 }}>
          {pool
            .filter((i) => !used.has(i.id))
            .map((item) => (
              <button
                key={item.id}
                {...drag(item)}
                title={item.name}
                style={{ background: 'none', border: 'none', display: 'grid', justifyItems: 'center', gap: 5 }}
                onClick={() => place(target, item)}
              >
                <ItemIcon src={item.icon_url} category={item.category} rank={item.rank} size={80} />
                <span className="small muted ellipsis" style={{ maxWidth: 84, fontSize: 11.5 }}>
                  {item.name}
                </span>
              </button>
            ))}
        </div>
      </div>
    </div>
  );
}
