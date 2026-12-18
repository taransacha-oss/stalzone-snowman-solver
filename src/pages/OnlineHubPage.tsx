import { useState } from 'react';
import {
  ArrowUpRight,
  BookOpen,
  Gavel,
  Map,
  Search,
  Shield,
  Ticket,
  UserSearch,
  Users,
  type LucideIcon,
} from 'lucide-react';
import { ItemSlot, type PickerItem } from '../components/ItemPicker';
import { attempt, Empty, fmt, Tabs } from '../components/ui';
import { currentLanguage, t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { ExboApiAuctionResult, ExboApiCharacterResult, RouteId, Server } from '../types/ipc';

interface OnlineHubPageProps {
  hasApiToken: boolean;
  server: Server;
  onNavigate: (route: RouteId) => void;
}

const LINKS: Array<{ label: string; path: string; icon: LucideIcon }> = [
  { label: t('Промокоды'), path: 'promocodes', icon: Ticket },
  { label: t('Гайды'), path: 'guides', icon: BookOpen },
  { label: t('Сборки игроков'), path: 'builds', icon: Shield },
  { label: t('Цены аукциона'), path: 'auction', icon: Gavel },
  { label: t('Игроки и кланы'), path: 'players', icon: Users },
  { label: t('Карта Зоны'), path: 'maps', icon: Map },
];

/** The official API keeps the servers outside the CIS apart. */
const REGIONS = [
  { id: 'eu', label: 'EU' },
  { id: 'na', label: 'NA' },
  { id: 'sea', label: 'SEA' },
] as const;
type Region = 'ru' | (typeof REGIONS)[number]['id'];

/** The wiki has an English version; there is no Ukrainian one. */
const WIKI = `https://stalzone.wiki/${currentLanguage() === 'en' ? 'en/' : ''}`;

function Auction({ region }: { region: Region }) {
  const [item, setItem] = useState<PickerItem | null>(null);
  const [result, setResult] = useState<ExboApiAuctionResult | null>(null);
  const [busy, setBusy] = useState(false);

  const load = async (next: PickerItem | null) => {
    if (!next || busy) return;
    setItem(next);
    setResult(null);
    setBusy(true);
    const res = await attempt(() => api.exboApiAuction(next.id, region));
    setBusy(false);
    if (res) setResult(res);
  };

  return (
    <div className="pda-panel stack">
      <span className="pda-panel-title">{t('Лоты на аукционе')}</span>
      <ItemSlot title={t('Предмет')} value={item} emptyLabel={t('Выбрать предмет')} size={84} onPick={load} />
      {busy && <div className="dim">{t('Загружаю лоты…')}</div>}
      {result && result.status !== 'ok' && <div className="notice danger">{result.message}</div>}
      {result?.status === 'ok' &&
        (result.lots.length === 0 ? (
          <div className="dim">{t('Сейчас никто не продаёт.')}</div>
        ) : (
          <table className="pda-table">
            <thead>
              <tr>
                <th>{t('Выкуп')}</th>
                <th>{t('Ставка')}</th>
                <th style={{ textAlign: 'right' }}>{t('До')}</th>
              </tr>
            </thead>
            <tbody>
              {result.lots.map((l, i) => (
                <tr key={i}>
                  <td style={{ fontWeight: 650 }}>
                    {l.buyout_price > 0 ? `${fmt(l.buyout_price)} ₽` : '—'}
                    {l.amount > 1 && <span className="dim"> ×{l.amount}</span>}
                  </td>
                  <td className="muted">{fmt(l.start_price)} ₽</td>
                  <td className="muted" style={{ textAlign: 'right' }}>
                    {l.end_time}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ))}
    </div>
  );
}

function Player({ region }: { region: Region }) {
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ExboApiCharacterResult | null>(null);
  const p = result?.profile;

  return (
    <div className="pda-panel stack">
      <span className="pda-panel-title">{t('Игрок')}</span>
      <form
        className="row nowrap"
        onSubmit={async (e) => {
          e.preventDefault();
          if (!name.trim() || busy) return;
          setBusy(true);
          const res = await attempt(() => api.exboApiCharacter(name.trim(), region));
          setBusy(false);
          if (res) setResult(res);
        }}
      >
        <input className="pda-input grow" value={name} onChange={(e) => setName(e.target.value)} placeholder={t('Ник')} />
        <button type="submit" className="pda-btn primary" disabled={busy || !name.trim()}>
          <Search size={16} />
          {t('Найти')}
        </button>
      </form>
      {result && result.status !== 'ok' && <div className="notice danger">{result.message}</div>}
      {p && (
        <table className="pda-table">
          <tbody>
            {[
              [t('Ник'), p.name],
              [t('Группировка'), p.faction],
              [t('Клан'), p.clan || t('нет')],
              ['K/D', `${fmt(p.kd, 2)} (${fmt(p.kills)} / ${fmt(p.deaths)})`],
              [t('В игре'), t('{0} ч', fmt(p.playtime_hours))],
            ].map(([label, value]) => (
              <tr key={label}>
                <td className="muted">{label}</td>
                <td style={{ textAlign: 'right', fontWeight: 600 }}>{value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export function OnlineHubPage({ hasApiToken, server, onNavigate }: OnlineHubPageProps) {
  const [abroad, setAbroad] = useState<(typeof REGIONS)[number]['id']>('eu');
  const region: Region = server === 'ru' ? 'ru' : abroad;
  return (
    <div className="stack">
      <div className="grid-3" style={{ gap: 10 }}>
        {LINKS.map(({ label, path, icon: Icon }) => (
          <button
            key={path}
            className="tile"
            style={{ padding: 18, background: 'var(--surface)' }}
            title={`stalzone.wiki/${path}`}
            onClick={() => api.openExternalUrl(WIKI + path)}
          >
            <Icon size={24} strokeWidth={1.7} color="var(--accent)" />
            <b className="grow">{label}</b>
            <ArrowUpRight size={18} color="var(--text-dim)" />
          </button>
        ))}
      </div>

      {hasApiToken ? (
        <>
          {server !== 'ru' && (
            <div>
              <Tabs value={abroad} options={REGIONS} onChange={setAbroad} />
            </div>
          )}
          <div key={region} className="grid-2" style={{ alignItems: 'start' }}>
            <Auction region={region} />
            <Player region={region} />
          </div>
        </>
      ) : (
        <div className="pda-panel">
          <Empty icon={UserSearch}>
            {t('Аукцион и профили игроков работают с токеном EXBO API.')}
            <div style={{ marginTop: 14 }}>
              <button className="pda-btn" onClick={() => onNavigate('settings')}>
                {t('Указать токен')}
              </button>
            </div>
          </Empty>
        </div>
      )}
    </div>
  );
}
