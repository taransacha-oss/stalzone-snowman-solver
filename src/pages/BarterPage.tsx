import { useEffect, useMemo, useState } from 'react';
import { ArrowRight, Check, Home, PackageCheck, Search, Zap } from 'lucide-react';
import { ItemIcon } from '../components/ItemIcon';
import { ItemSlot, type PickerItem } from '../components/ItemPicker';
import { attempt, Empty, fmt, Kpi, plural, Tabs } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { BarterTarget, BarterTreeNode, BarterTreeResult, HideoutRecipe } from '../types/ipc';

const VIEWS = [
  { id: 'barter', label: t('Обмен на базах') },
  { id: 'hideout', label: t('Убежище') },
] as const;

const normalize = (s: string) => s.toLowerCase().replace(/ё/g, 'е');

function Node({
  node,
  depth,
  owned,
  onToggle,
}: {
  node: BarterTreeNode;
  depth: number;
  owned: Set<string>;
  onToggle: (id: string) => void;
}) {
  const have = owned.has(node.item_id);
  const place = node.settlement && `${node.settlement}${node.settlement_level ? t(', уровень {0}', node.settlement_level) : ''}`;
  return (
    <>
      <button
        className={`tile ${have ? 'done' : ''}`}
        style={{ marginLeft: depth * 28, width: `calc(100% - ${depth * 28}px)` }}
        title={have ? t('Уже есть') : t('Отметить, что уже есть')}
        onClick={() => onToggle(node.item_id)}
      >
        <ItemIcon src={node.icon_url} rank={node.rank} size={depth === 0 ? 84 : 60} />
        <span className="grow">
          <span className={`rank-${node.rank}`} style={{ display: 'block', fontWeight: 600 }}>
            {node.name}
          </span>
          <span className="small dim">
            {[place, node.money > 0 && `${fmt(node.money)} ₽`].filter(Boolean).join(' · ')}
          </span>
        </span>
        {node.quantity > 1 && <b className="mono">×{fmt(node.quantity)}</b>}
        {have && <PackageCheck size={20} color="var(--ok)" />}
      </button>
      {!have &&
        node.children.map((c, i) => (
          <Node key={`${c.item_id}_${i}`} node={c} depth={depth + 1} owned={owned} onToggle={onToggle} />
        ))}
    </>
  );
}

function BarterView() {
  const [targets, setTargets] = useState<BarterTarget[]>([]);
  const [target, setTarget] = useState<PickerItem | null>(null);
  const [owned, setOwned] = useState<Set<string>>(new Set());
  const [bought, setBought] = useState<Set<string>>(new Set());
  const [tree, setTree] = useState<BarterTreeResult | null>(null);

  const items = useMemo(() => {
    const unique = new Map<string, PickerItem>();
    for (const target of targets) {
      if (unique.has(target.item_id)) continue;
      unique.set(target.item_id, {
        id: target.item_id,
        name: target.name,
        rank: target.rank,
        icon_url: target.icon_url,
        category: target.category,
        note: t('{0}, уровень {1}', target.settlement, target.settlement_level),
      });
    }
    return [...unique.values()];
  }, [targets]);

  useEffect(() => {
    attempt(() => api.listBarterTargets()).then((t) => t && setTargets(t));
  }, []);

  useEffect(() => {
    if (target || !items[0]) return;
    const masters = items.filter((i) => i.rank === 'MASTER');
    setTarget(masters.find((i) => i.category.startsWith('weapon')) ?? masters[0] ?? items[0]);
  }, [items, target]);

  useEffect(() => {
    if (!target) return;
    let cancelled = false;
    attempt(() => api.calcBarterTree(target.id, [...owned])).then((r) => !cancelled && r && setTree(r));
    return () => {
      cancelled = true;
    };
  }, [target, owned]);

  const toggle = (set: Set<string>, id: string) => {
    const next = new Set(set);
    if (!next.delete(id)) next.add(id);
    return next;
  };

  return (
    <div className="split-main-side">
      <div className="pda-panel stack">
        <ItemSlot
          title={t('Что хочешь получить')}
          items={items}
          value={target}
          sub={target?.note}
          size={104}
          onPick={(i) => {
            if (!i) return;
            setTarget(i);
            setOwned(new Set());
            setBought(new Set());
          }}
        />
        {tree && (
          <div className="stack tight">
            {tree.root.children.length > 0 && <div className="dim">{t('Нажми на то, что уже есть, и оно выпадет из расчёта.')}</div>}
            {tree.root.children.map((c, i) => (
              <Node key={`${c.item_id}_${i}`} node={c} depth={0} owned={owned} onToggle={(id) => setOwned(toggle(owned, id))} />
            ))}
          </div>
        )}
      </div>

      {tree && (
        <div className="stack" style={{ position: 'sticky', top: 0 }}>
          <Kpi
            label={t('Нужно денег')}
            value={`${fmt(tree.total_money)} ₽`}
            tone="accent"
            sub={
              tree.total_trade_coins > 0
                ? `+ ${plural(tree.total_trade_coins, 'обменная монета', 'обменные монеты', 'обменных монет')}`
                : undefined
            }
          />
          <div className="pda-panel stack">
            <div className="pda-panel-header">
              <span className="pda-panel-title">{t('Собрать')}</span>
              <span className="small dim">
                {tree.shopping_list.filter((i) => bought.has(i.item_id)).length} {t('из {0}', tree.shopping_list.length)}
              </span>
            </div>
            <div className="stack tight" style={{ maxHeight: 'calc(100vh - 330px)', overflowY: 'auto' }}>
              {tree.shopping_list.map((it) => {
                const done = bought.has(it.item_id);
                return (
                  <button
                    key={it.item_id}
                    className={`tile ${done ? 'done' : ''}`}
                    onClick={() => setBought(toggle(bought, it.item_id))}
                  >
                    <ItemIcon src={it.icon_url} rank={it.rank} size={56} />
                    <span className={`grow rank-${it.rank}`} style={{ fontWeight: 600 }}>
                      {it.name}
                    </span>
                    {done ? <Check size={19} color="var(--ok)" /> : <b className="mono">×{fmt(it.quantity)}</b>}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function HideoutView() {
  const [recipes, setRecipes] = useState<HideoutRecipe[] | null>(null);
  const [query, setQuery] = useState('');
  const [station, setStation] = useState('');

  useEffect(() => {
    attempt(() => api.listHideoutRecipes()).then((r) => setRecipes(r ?? []));
  }, []);

  const stations = useMemo(() => [...new Set((recipes ?? []).map((r) => r.station))], [recipes]);
  const q = normalize(query.trim());
  const visible = (recipes ?? []).filter(
    (r) =>
      (!station || r.station === station) &&
      (!q || normalize([r.name, ...r.ingredients.map((i) => i.name)].join(' ')).includes(q)),
  );

  return (
    <div className="stack">
      <div className="row">
        <div style={{ position: 'relative', width: 300 }}>
          <Search size={17} color="var(--text-dim)" style={{ position: 'absolute', left: 13, top: 11 }} />
          <input
            className="pda-input"
            style={{ width: '100%', paddingLeft: 39, background: 'var(--surface)' }}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t('Рецепт или ресурс')}
          />
        </div>
        <div className="chips">
          {['', ...stations].map((s) => (
            <button key={s || 'all'} className={`chip ${station === s ? 'active' : ''}`} onClick={() => setStation(s)}>
              {s || t('Все')}
            </button>
          ))}
        </div>
      </div>

      {recipes && visible.length === 0 && (
        <div className="pda-panel">
          <Empty icon={Home}>{t('Таких рецептов нет.')}</Empty>
        </div>
      )}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(400px, 1fr))', gap: 12 }}>
        {visible.map((r) => (
          <div key={r.id} className="pda-panel row nowrap" style={{ padding: 14, gap: 14 }}>
            <div className="row grow" style={{ gap: 8 }}>
              {r.ingredients.map((i, k) => (
                <span key={k} title={i.name} style={{ display: 'grid', justifyItems: 'center', gap: 4 }}>
                  <ItemIcon src={i.icon_url} rank={i.rank} size={64} />
                  <span className="small mono muted">×{fmt(i.quantity)}</span>
                </span>
              ))}
            </div>
            <ArrowRight size={19} color="var(--text-dim)" style={{ flexShrink: 0 }} />
            <div style={{ width: 150, display: 'grid', justifyItems: 'center', gap: 6, textAlign: 'center' }}>
              <ItemIcon src={r.icon_url} rank={r.result_rank} size={92} />
              <b className={`rank-${r.result_rank}`} style={{ fontSize: 13, lineHeight: 1.25 }}>
                {r.result_item}
                {r.result_qty > 1 && ` ×${r.result_qty}`}
              </b>
              <span className="small dim row nowrap" style={{ gap: 4 }}>
                <Zap size={13} />
                {fmt(r.energy_cost)}
              </span>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function BarterPage() {
  const [view, setView] = useState<'barter' | 'hideout'>('barter');
  return (
    <div className="stack">
      <div>
        <Tabs<'barter' | 'hideout'> value={view} options={VIEWS} onChange={setView} />
      </div>
      {view === 'barter' ? <BarterView /> : <HideoutView />}
    </div>
  );
}

