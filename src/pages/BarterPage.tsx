import { useEffect, useState } from 'react';
import { CheckSquare, GitBranch, Square } from 'lucide-react';
import { api } from '../lib/ipc';
import type { BarterTarget, BarterTreeNode, BarterTreeResult, HideoutRecipe } from '../types/ipc';

export function BarterPage() {
  const [tab, setTab] = useState<'barter' | 'hideout'>('barter');
  const [targets, setTargets] = useState<BarterTarget[]>([]);
  const [targetId, setTargetId] = useState('w_ak15');
  const [ownedIds, setOwnedIds] = useState<string[]>([]);
  const [checkedShop, setCheckedShop] = useState<Record<string, boolean>>({});
  const [tree, setTree] = useState<BarterTreeResult | null>(null);
  const [hideout, setHideout] = useState<HideoutRecipe[]>([]);

  useEffect(() => {
    api.listBarterTargets().then((list) => {
      setTargets(list);
      if (list.length > 0 && !list.some((x) => x.item_id === targetId)) {
        setTargetId(list[0].item_id);
      }
    });
    api.listHideoutRecipes().then(setHideout);
  }, []);

  useEffect(() => {
    if (!targetId) return;
    api.calcBarterTree(targetId, ownedIds).then(setTree);
  }, [targetId, ownedIds]);

  const toggleOwned = (id: string) => {
    setOwnedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const renderNode = (node: BarterTreeNode, depth = 0) => {
    const isOwned = ownedIds.includes(node.item_id);
    return (
      <div key={`${node.item_id}_${depth}`} style={{ marginLeft: depth * 18, marginTop: 6 }}>
        <div
          className={`row-between rank-border-${node.rank}`}
          style={{
            padding: '7px 10px',
            background: isOwned ? 'var(--ok-dim)' : 'var(--bg)',
            border: isOwned ? '1px solid rgba(60, 163, 116, 0.4)' : '1px solid var(--border)',
            borderRadius: 'var(--radius)',
          }}
        >
          <div className="row">
            <button
              className="pda-btn icon-only sm"
              onClick={() => toggleOwned(node.item_id)}
              title="Отметить как уже имеющийся (исключить ветку)"
            >
              {isOwned ? (
                <CheckSquare size={14} strokeWidth={1.7} style={{ color: 'var(--ok)' }} />
              ) : (
                <Square size={14} strokeWidth={1.6} />
              )}
            </button>
            <div>
              <div
                className={`rank-${node.rank}`}
                style={{ fontWeight: 600, fontSize: 12.5, textDecoration: isOwned ? 'line-through' : 'none' }}
              >
                {node.name} {node.quantity > 1 ? `x${node.quantity}` : ''}
              </div>
              {node.settlement && (
                <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                  {node.settlement} · ур. {node.settlement_level}
                  {node.money > 0 ? ` · ${node.money.toLocaleString('ru-RU')} руб.` : ''}
                </div>
              )}
            </div>
          </div>
          {isOwned && <span className="pda-tag ok">Есть в наличии</span>}
        </div>
        {!isOwned && node.children.map((ch) => renderNode(ch, depth + 1))}
      </div>
    );
  };

  return (
    <div className="stack">
      <div className="row-between">
        <div className="pda-tabs">
          <button className={`pda-tab ${tab === 'barter' ? 'active' : ''}`} onClick={() => setTab('barter')}>
            <GitBranch size={13} strokeWidth={1.6} style={{ marginRight: 5, verticalAlign: -2 }} />
            Дерево бартера (14 баз)
          </button>
          <button className={`pda-tab ${tab === 'hideout' ? 'active' : ''}`} onClick={() => setTab('hideout')}>
            Убежище ({hideout.length})
          </button>
        </div>

        {tab === 'barter' && (
          <div className="row">
            <select
              className="pda-select"
              style={{ minWidth: 260 }}
              value={targetId}
              onChange={(e) => {
                setTargetId(e.target.value);
                setOwnedIds([]);
                setCheckedShop({});
              }}
            >
              {targets.map((t) => (
                <option key={t.item_id} value={t.item_id}>
                  {t.name} — {t.settlement} (ур. {t.settlement_level})
                </option>
              ))}
            </select>
            {ownedIds.length > 0 && (
              <button className="pda-btn sm" onClick={() => setOwnedIds([])}>
                Сбросить отметки ({ownedIds.length})
              </button>
            )}
          </div>
        )}
      </div>

      {tab === 'barter' && tree ? (
        <div className="split-main-side">
          <div className="pda-panel">
            <div className="pda-panel-header">
              <span className="pda-panel-title">Цепочка крафта (отмечайте уже имеющиеся предметы)</span>
            </div>
            {renderNode(tree.root, 0)}
          </div>

          <div className="stack">
            <div className="pda-kpi-grid" style={{ gridTemplateColumns: 'repeat(2, 1fr)' }}>
              <div className="pda-kpi">
                <div className="pda-kpi-label">Итого рублей</div>
                <div className="pda-kpi-value" style={{ color: 'var(--gold-bright)' }}>
                  {tree.total_money.toLocaleString('ru-RU')}
                </div>
                <div className="pda-kpi-sub mono">Обменные монеты: {tree.total_trade_coins}</div>
              </div>
              <div className="pda-kpi">
                <div className="pda-kpi-label">Позиций ресурсов</div>
                <div className="pda-kpi-value">{tree.shopping_list.length}</div>
                <div className="pda-kpi-sub mono">
                  Собрано: {Object.values(checkedShop).filter(Boolean).length}/{tree.shopping_list.length}
                </div>
              </div>
            </div>

            <div className="pda-panel stack">
              <div className="pda-panel-header" style={{ marginBottom: 4 }}>
                <span className="pda-panel-title">Итоговый список закупки / фарма</span>
              </div>
              <div className="stack" style={{ gap: 5 }}>
                {tree.shopping_list.map((it) => {
                  const done = !!checkedShop[it.item_id];
                  return (
                    <div
                      key={it.item_id}
                      className="row-between"
                      onClick={() => setCheckedShop((p) => ({ ...p, [it.item_id]: !p[it.item_id] }))}
                      style={{
                        padding: '7px 10px',
                        background: done ? 'var(--ok-dim)' : 'var(--bg)',
                        border: '1px solid var(--border)',
                        borderRadius: 'var(--radius)',
                        cursor: 'pointer',
                      }}
                    >
                      <div className="row">
                        {done ? (
                          <CheckSquare size={14} strokeWidth={1.7} style={{ color: 'var(--ok)' }} />
                        ) : (
                          <Square size={14} strokeWidth={1.6} style={{ color: 'var(--text-muted)' }} />
                        )}
                        <span style={{ textDecoration: done ? 'line-through' : 'none', fontSize: 12.5 }}>{it.name}</span>
                      </div>
                      <span className="mono" style={{ fontWeight: 700, color: 'var(--gold-bright)' }}>
                        x{it.quantity}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      ) : (
        <div className="pda-panel">
          <div className="pda-table-wrap">
            <table className="pda-table">
              <thead>
                <tr>
                  <th>Рецепт Убежища</th>
                  <th>Станция</th>
                  <th>Выход</th>
                  <th>Ингредиенты</th>
                  <th style={{ textAlign: 'right' }}>Энергия / Время</th>
                </tr>
              </thead>
              <tbody>
                {hideout.map((h) => (
                  <tr key={h.id}>
                    <td style={{ fontWeight: 600 }}>{h.name}</td>
                    <td>
                      <span className="pda-tag accent">
                        {h.station} ур.{h.level}
                      </span>
                    </td>
                    <td className="mono">
                      {h.result_item} x{h.result_qty}
                    </td>
                    <td style={{ color: 'var(--text-muted)', fontSize: 11.5 }}>
                      {h.ingredients.map((i) => `${i.name} x${i.quantity}`).join(', ')}
                    </td>
                    <td className="mono" style={{ textAlign: 'right' }}>
                      {h.energy_cost} эн. · {Math.round(h.craft_time_sec / 60)} мин
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
