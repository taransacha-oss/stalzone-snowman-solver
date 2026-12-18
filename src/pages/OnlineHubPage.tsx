import { useState } from 'react';
import { ExternalLink, Globe, KeyRound, Search, ShoppingBag, UserSearch } from 'lucide-react';
import { api } from '../lib/ipc';
import type { ExboApiAuctionResult, ExboApiCharacterResult, RouteId } from '../types/ipc';

interface OnlineHubPageProps {
  hasApiToken: boolean;
  onNavigate: (route: RouteId) => void;
}

const WIKI_SECTIONS = [
  {
    title: 'Промокоды STALZONE',
    desc: 'Актуальные промокоды на кейсы, расходники и премиум с быстрой проверкой срока действия.',
    url: 'https://stalzone.wiki/promocodes',
    tag: 'Комьюнити',
  },
  {
    title: 'Гайды и прохождения',
    desc: 'Квесты, маршруты Севера, фарм сигналов, гайды по боссам и тактике КВ.',
    url: 'https://stalzone.wiki/guides',
    tag: 'Справочник',
  },
  {
    title: 'Публичные сборки сообщества',
    desc: 'Библиотека проверенных сборок артефактов и снаряжения от игроков.',
    url: 'https://stalzone.wiki/builds',
    tag: 'Сборки',
  },
  {
    title: 'Торговая площадка и цены',
    desc: 'Мониторинг динамики цен и редких лотов на аукционе.',
    url: 'https://stalzone.wiki/auction',
    tag: 'Рынок',
  },
  {
    title: 'Поиск игроков и кланов',
    desc: 'Профили сталкеров, фракции, статистика и клановые рейтинги.',
    url: 'https://stalzone.wiki/players',
    tag: 'Профили',
  },
  {
    title: 'Интерактивная карта Зоны',
    desc: 'Аномалии, тайники, споты мутантов, сигналы и переходы локаций.',
    url: 'https://stalzone.wiki/maps',
    tag: 'Карта',
  },
];

export function OnlineHubPage({ hasApiToken, onNavigate }: OnlineHubPageProps) {
  const [auctionItemId, setAuctionItemId] = useState('w_ak15');
  const [auctionRes, setAuctionRes] = useState<ExboApiAuctionResult | null>(null);
  const [charName, setCharName] = useState('');
  const [charRes, setCharRes] = useState<ExboApiCharacterResult | null>(null);
  const [loadingAuc, setLoadingAuc] = useState(false);
  const [loadingChar, setLoadingChar] = useState(false);

  return (
    <div className="stack">
      {/* Community Launchers */}
      <div className="pda-panel stack">
        <div className="pda-panel-header" style={{ marginBottom: 4 }}>
          <span className="pda-panel-title">
            <Globe size={14} strokeWidth={1.6} style={{ color: 'var(--accent)' }} />
            Онлайн-разделы stalzone.wiki (официальные веб-страницы)
          </span>
        </div>
        <div className="grid-3">
          {WIKI_SECTIONS.map((s) => (
            <div
              key={s.url}
              className="stack"
              style={{
                padding: 12,
                background: 'var(--bg)',
                border: '1px solid var(--border)',
                borderRadius: 'var(--radius)',
                justifyContent: 'space-between',
              }}
            >
              <div>
                <div className="row-between" style={{ marginBottom: 5 }}>
                  <span style={{ fontWeight: 600, fontSize: 12.5 }}>{s.title}</span>
                  <span className="pda-tag">{s.tag}</span>
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--text-muted)', lineHeight: 1.45 }}>{s.desc}</div>
              </div>
              <button className="pda-btn sm accent" style={{ alignSelf: 'flex-start' }} onClick={() => api.openExternalUrl(s.url)}>
                <ExternalLink size={12} strokeWidth={1.6} />
                Открыть в браузере
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* Native Official EXBO Public API Section */}
      <div className="pda-panel stack">
        <div className="pda-panel-header" style={{ marginBottom: 4 }}>
          <span className="pda-panel-title">
            <KeyRound size={14} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
            Официальный EXBO Public API (eapi.stalcraft.net)
          </span>
          {!hasApiToken ? (
            <button className="pda-btn sm primary" onClick={() => onNavigate('settings')}>
              Указать App Token в Настройках
            </button>
          ) : (
            <span className="pda-tag ok">Токен настроен</span>
          )}
        </div>

        <div className="grid-2">
          {/* Auction Lookup */}
          <div className="stack" style={{ padding: 12, background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: 'var(--radius)' }}>
            <div className="row" style={{ fontWeight: 600 }}>
              <ShoppingBag size={14} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
              Живые лоты аукциона
            </div>
            <div className="row">
              <input
                className="pda-input mono"
                style={{ flex: 1 }}
                value={auctionItemId}
                onChange={(e) => setAuctionItemId(e.target.value)}
                placeholder="ID предмета EXBO (напр. 4q7p)"
              />
              <button
                className="pda-btn accent"
                disabled={loadingAuc}
                onClick={async () => {
                  setLoadingAuc(true);
                  try {
                    setAuctionRes(await api.exboApiAuction(auctionItemId));
                  } finally {
                    setLoadingAuc(false);
                  }
                }}
              >
                <Search size={13} strokeWidth={1.6} />
                Запрос
              </button>
            </div>
            {auctionRes && auctionRes.status !== 'ok' && (
              <div className="pda-tag gold" style={{ whiteSpace: 'normal', padding: '7px 9px' }}>
                {auctionRes.message}
              </div>
            )}
            {auctionRes && auctionRes.status === 'ok' && (
              <div className="pda-table-wrap">
                <table className="pda-table">
                  <thead>
                    <tr>
                      <th>Лот</th>
                      <th>Ставка</th>
                      <th>Выкуп</th>
                      <th>Осталось</th>
                    </tr>
                  </thead>
                  <tbody>
                    {auctionRes.lots.map((l, idx) => (
                      <tr key={idx}>
                        <td>{l.item_name}</td>
                        <td className="mono">{l.start_price.toLocaleString('ru-RU')}</td>
                        <td className="mono" style={{ color: 'var(--gold-bright)', fontWeight: 700 }}>
                          {l.buyout_price.toLocaleString('ru-RU')}
                        </td>
                        <td className="mono">{l.end_time}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Character Lookup */}
          <div className="stack" style={{ padding: 12, background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: 'var(--radius)' }}>
            <div className="row" style={{ fontWeight: 600 }}>
              <UserSearch size={14} strokeWidth={1.6} style={{ color: 'var(--accent)' }} />
              Поиск профиля игрока
            </div>
            <div className="row">
              <input
                className="pda-input"
                style={{ flex: 1 }}
                value={charName}
                onChange={(e) => setCharName(e.target.value)}
                placeholder="Позывной сталкера (регион RU)"
              />
              <button
                className="pda-btn accent"
                disabled={loadingChar || !charName.trim()}
                onClick={async () => {
                  setLoadingChar(true);
                  try {
                    setCharRes(await api.exboApiCharacter(charName.trim()));
                  } finally {
                    setLoadingChar(false);
                  }
                }}
              >
                <Search size={13} strokeWidth={1.6} />
                Найти
              </button>
            </div>
            {charRes && charRes.status !== 'ok' && (
              <div className="pda-tag gold" style={{ whiteSpace: 'normal', padding: '7px 9px' }}>
                {charRes.message}
              </div>
            )}
            {charRes && charRes.status === 'ok' && charRes.profile && (
              <div className="stack" style={{ gap: 5, fontSize: 12 }}>
                <div className="row-between">
                  <span style={{ color: 'var(--text-muted)' }}>Игрок / Фракция</span>
                  <span style={{ fontWeight: 700 }}>
                    {charRes.profile.name} · {charRes.profile.faction}
                  </span>
                </div>
                <div className="row-between">
                  <span style={{ color: 'var(--text-muted)' }}>Клан</span>
                  <span>{charRes.profile.clan || 'Без клана'}</span>
                </div>
                <div className="row-between">
                  <span style={{ color: 'var(--text-muted)' }}>K/D (Убийств / Смертей)</span>
                  <span className="mono" style={{ color: 'var(--gold-bright)', fontWeight: 700 }}>
                    {charRes.profile.kd.toFixed(2)} ({charRes.profile.kills} / {charRes.profile.deaths})
                  </span>
                </div>
                <div className="row-between">
                  <span style={{ color: 'var(--text-muted)' }}>Наиграно</span>
                  <span className="mono">{charRes.profile.playtime_hours} ч</span>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
