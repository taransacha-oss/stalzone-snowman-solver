import { useEffect, useState } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  Compass,
  Crosshair,
  Search,
  Sliders,
  Snowflake,
} from 'lucide-react';
import { CommandPalette } from './components/CommandPalette';
import { OnboardingWizard } from './components/OnboardingWizard';
import { SnowfallCanvas } from './components/SnowfallCanvas';
import { UpdateDialog } from './components/UpdateDialog';
import { api, subscribeEvent } from './lib/ipc';
import { DEFAULT_CONFIG } from './lib/mockData';
import { NAV_GROUPS, NAV_ITEMS, ROUTE_MAP } from './lib/nav';
import { BarterPage } from './pages/BarterPage';
import { BuildsPage } from './pages/BuildsPage';
import { DiagnosticsPage } from './pages/DiagnosticsPage';
import { EconomyPage } from './pages/EconomyPage';
import { ItemsPage } from './pages/ItemsPage';
import { MapPage } from './pages/MapPage';
import { ModulesPage } from './pages/ModulesPage';
import { OnlineHubPage } from './pages/OnlineHubPage';
import { PatternsPage } from './pages/PatternsPage';
import { PdaFormatPage } from './pages/PdaFormatPage';
import { SensitivityPage } from './pages/SensitivityPage';
import { SettingsPage } from './pages/SettingsPage';
import { SimulatorPage } from './pages/SimulatorPage';
import { SnowmanPage } from './pages/SnowmanPage';
import { StatsPage } from './pages/StatsPage';
import { TierListPage } from './pages/TierListPage';
import { TtkPage } from './pages/TtkPage';
import { UpgradesPage } from './pages/UpgradesPage';
import type { AppConfig, AppInfo, RouteId, UpdateInfo } from './types/ipc';

function getInitialRoute(): RouteId {
  if (typeof window === 'undefined') return 'snowman';
  const params = new URLSearchParams(window.location.search);
  const r = params.get('route') as RouteId | null;
  if (r && r in ROUTE_MAP) return r;
  return 'snowman';
}

export function App() {
  const [route, setRoute] = useState<RouteId>(getInitialRoute);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [config, setConfig] = useState<AppConfig>(DEFAULT_CONFIG);
  const [appInfo, setAppInfo] = useState<AppInfo | null>(null);
  const [collapsed, setCollapsed] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(() => {
    if (typeof window === 'undefined') return false;
    return new URLSearchParams(window.location.search).get('palette') === '1';
  });
  const [wizardOpen, setWizardOpen] = useState(false);
  const [updateInfo, setUpdateInfo] = useState<UpdateInfo | null>(null);

  useEffect(() => {
    Promise.all([api.getConfig(), api.getAppInfo()]).then(([cfg, info]) => {
      setConfig(cfg);
      setCollapsed(cfg.sidebar_collapsed);
      setAppInfo(info);
      document.documentElement.setAttribute('data-theme', cfg.theme || 'winter');
      if (!cfg.onboarding_completed) {
        setWizardOpen(true);
      }
    });
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', config.theme || 'winter');
  }, [config.theme]);

  // Global Ctrl+K shortcut
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  // Tauri host events
  useEffect(() => {
    const unsubs: Array<() => void> = [];
    subscribeEvent<string>('nav:open_route', (nextRoute) => {
      if (nextRoute && nextRoute in ROUTE_MAP) {
        setRoute(nextRoute as RouteId);
      }
    }).then((fn) => unsubs.push(fn));

    subscribeEvent<UpdateInfo>('update:available', (info) => {
      setUpdateInfo(info);
    }).then((fn) => unsubs.push(fn));

    return () => {
      unsubs.forEach((fn) => fn());
    };
  }, []);

  const updateConfig = async (next: AppConfig) => {
    setConfig(next);
    await api.saveConfig(next);
  };

  const navigate = (nextRoute: RouteId, itemId?: string) => {
    setRoute(nextRoute);
    if (itemId) setSelectedItemId(itemId);
  };

  const toggleSidebar = () => {
    const nextCollapsed = !collapsed;
    setCollapsed(nextCollapsed);
    updateConfig({ ...config, sidebar_collapsed: nextCollapsed });
  };

  const activeNav = ROUTE_MAP[route];

  const renderPage = () => {
    switch (route) {
      case 'snowman':
        return <SnowmanPage />;
      case 'stats':
        return <StatsPage />;
      case 'patterns':
        return <PatternsPage config={config} onUpdateConfig={updateConfig} />;
      case 'simulator':
        return <SimulatorPage />;
      case 'items':
        return <ItemsPage initialItemId={selectedItemId} />;
      case 'builds':
        return <BuildsPage />;
      case 'ttk':
        return <TtkPage />;
      case 'modules':
        return <ModulesPage />;
      case 'barter':
        return <BarterPage />;
      case 'upgrades':
        return <UpgradesPage />;
      case 'sensitivity':
        return <SensitivityPage />;
      case 'pda_format':
        return <PdaFormatPage />;
      case 'economy':
        return <EconomyPage />;
      case 'tier_list':
        return <TierListPage />;
      case 'map':
        return <MapPage config={config} onUpdateConfig={updateConfig} />;
      case 'online_hub':
        return <OnlineHubPage hasApiToken={Boolean(config.exbo_api_token.trim())} onNavigate={navigate} />;
      case 'settings':
        return (
          <SettingsPage
            config={config}
            onUpdateConfig={updateConfig}
            onOpenOnboarding={() => setWizardOpen(true)}
            onUpdateFound={setUpdateInfo}
            onNavigate={navigate}
          />
        );
      case 'diagnostics':
        return <DiagnosticsPage />;
    }
  };

  return (
    <>
      <SnowfallCanvas enabled={config.snowfall_enabled} intensity={config.snowfall_intensity} />

      <div className="pda-shell">
        {/* Collapsible Left PDA Sidebar */}
        <aside className={`pda-sidebar ${collapsed ? 'collapsed' : ''}`}>
          <div className="pda-brand">
            <div className="pda-brand-left">
              <div className="pda-brand-mark" title="STALZONE MASTER v2.0.0">
                <Crosshair size={15} strokeWidth={1.8} />
              </div>
              {!collapsed && (
                <div style={{ minWidth: 0 }}>
                  <div className="pda-brand-title">STALZONE MASTER</div>
                  <div className="pda-brand-ver">v{appInfo?.version ?? '2.0.0'} · PDA</div>
                </div>
              )}
            </div>
            {!collapsed && (
              <button className="pda-btn icon-only sm" onClick={toggleSidebar} title="Свернуть панель">
                <ChevronLeft size={14} strokeWidth={1.6} />
              </button>
            )}
          </div>

          <nav className="pda-nav">
            {NAV_GROUPS.map((grp) => {
              const items = NAV_ITEMS.filter((i) => i.group === grp.id);
              return (
                <div key={grp.id}>
                  {!collapsed && <div className="pda-nav-group-label">{grp.label}</div>}
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
                    {items.map((item) => {
                      const Icon = item.icon;
                      const isActive = route === item.id;
                      return (
                        <button
                          key={item.id}
                          className={`pda-nav-item ${isActive ? 'active' : ''}`}
                          onClick={() => navigate(item.id)}
                          title={collapsed ? item.label : undefined}
                        >
                          <Icon size={15} strokeWidth={1.6} style={{ flexShrink: 0 }} />
                          {!collapsed && (
                            <>
                              <span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                                {item.label}
                              </span>
                              {item.badge && <span className="nav-badge">{item.badge}</span>}
                            </>
                          )}
                        </button>
                      );
                    })}

                    {grp.id === 'system' && (
                      <button
                        className="pda-nav-item"
                        onClick={() => setWizardOpen(true)}
                        title={collapsed ? 'Мастер автонастройки' : undefined}
                      >
                        <Sliders size={15} strokeWidth={1.6} style={{ flexShrink: 0 }} />
                        {!collapsed && <span>Мастер автонастройки</span>}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </nav>

          <div className="pda-sidebar-footer">
            {collapsed ? (
              <button className="pda-btn icon-only sm" style={{ width: '100%' }} onClick={toggleSidebar} title="Развернуть">
                <ChevronRight size={14} strokeWidth={1.6} />
              </button>
            ) : (
              <div className="row-between" style={{ fontSize: 11, color: 'var(--text-dim)', padding: '2px 4px' }}>
                <span className="mono">EXBO DB: {appInfo?.db_items_count ?? 2415}</span>
                <span className="pda-tag ok" style={{ padding: '0 5px', fontSize: 10 }}>
                  SAFE
                </span>
              </div>
            )}
          </div>
        </aside>

        {/* Main Workspace */}
        <div className="pda-main">
          <header className="pda-topbar">
            <div className="pda-topbar-title">
              <h1>{activeNav.shortTitle}</h1>
              <span className="pda-topbar-sub">{activeNav.subtitle}</span>
            </div>

            <div className="pda-topbar-actions">
              <button className="pda-search-trigger" onClick={() => setPaletteOpen(true)}>
                <Search size={13} strokeWidth={1.6} />
                <span>Поиск EXBO / разделы...</span>
                <span className="pda-kbd">Ctrl+K</span>
              </button>

              <button
                className="pda-btn sm"
                onClick={() => api.mapToggle()}
                title="Показать / скрыть Карту Зоны (Alt+M)"
              >
                <Compass size={13} strokeWidth={1.6} />
                Карта
              </button>

              <button
                className={`pda-btn icon-only sm ${config.snowfall_enabled ? 'accent' : ''}`}
                onClick={() => updateConfig({ ...config, snowfall_enabled: !config.snowfall_enabled })}
                title="Включить / выключить снегопад"
              >
                <Snowflake size={13} strokeWidth={1.6} />
              </button>
            </div>
          </header>

          <main className="pda-content">{renderPage()}</main>
        </div>
      </div>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} onNavigate={navigate} />

      <UpdateDialog
        info={updateInfo}
        onClose={() => setUpdateInfo(null)}
        onSkipVersion={(ver) => updateConfig({ ...config, skipped_version: ver })}
      />

      <OnboardingWizard
        open={wizardOpen}
        config={config}
        onUpdateConfig={updateConfig}
        onClose={() => setWizardOpen(false)}
      />
    </>
  );
}
export default App;
