import { useEffect, useRef, useState } from 'react';
import { Search } from 'lucide-react';
import { CommandPalette } from './components/CommandPalette';
import { Garland, NewYearCountdown } from './components/Festive';
import { OnboardingWizard } from './components/OnboardingWizard';
import { SnowfallCanvas } from './components/SnowfallCanvas';
import { attempt, Toaster } from './components/ui';
import { UpdateDialog } from './components/UpdateDialog';
import { currentLanguage, t } from './lib/i18n';
import { api, subscribeEvent } from './lib/ipc';
import { DEFAULT_CONFIG } from './lib/mockData';
import { NAV_SECTIONS, ROUTE_SECTION, SETTINGS_SECTION, type NavSection } from './lib/nav';
import { BarterPage } from './pages/BarterPage';
import { BuildsPage } from './pages/BuildsPage';
import { DiagnosticsPage } from './pages/DiagnosticsPage';
import { EconomyPage } from './pages/EconomyPage';
import { ItemsPage } from './pages/ItemsPage';
import { ModulesPage } from './pages/ModulesPage';
import { OnlineHubPage } from './pages/OnlineHubPage';
import { PatternsPage } from './pages/PatternsPage';
import { PdaFormatPage } from './pages/PdaFormatPage';
import { SensitivityPage } from './pages/SensitivityPage';
import { SettingsPage } from './pages/SettingsPage';
import { SnowmanPage } from './pages/SnowmanPage';
import { StatsPage } from './pages/StatsPage';
import { TierListPage } from './pages/TierListPage';
import { TtkPage } from './pages/TtkPage';
import { UpgradesPage } from './pages/UpgradesPage';
import type { AppConfig, RouteId, UpdateInfo } from './types/ipc';

function getInitialRoute(): RouteId {
  if (typeof window === 'undefined') return 'snowman';
  const params = new URLSearchParams(window.location.search);
  const r = params.get('route') as RouteId | null;
  if (r && r in ROUTE_SECTION) return r;
  return 'snowman';
}

export function App() {
  const [route, setRoute] = useState<RouteId>(getInitialRoute);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [config, setConfig] = useState<AppConfig>(DEFAULT_CONFIG);
  const lastRoutes = useRef<Record<string, RouteId>>({});
  const saveSeq = useRef(0);
  const [paletteOpen, setPaletteOpen] = useState(() => {
    if (typeof window === 'undefined') return false;
    return new URLSearchParams(window.location.search).get('palette') === '1';
  });
  const [wizardOpen, setWizardOpen] = useState(false);
  const [updateInfo, setUpdateInfo] = useState<UpdateInfo | null>(null);

  useEffect(() => {
    api.getConfig().then((cfg) => {
      setConfig(cfg);
      if (!cfg.onboarding_completed) {
        setWizardOpen(true);
      }
    });
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', config.theme || 'winter');
  }, [config.theme]);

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
      if (nextRoute && nextRoute in ROUTE_SECTION) {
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
    const seq = ++saveSeq.current;
    const changed = Object.fromEntries(
      Object.entries(next).filter(([key, value]) => value !== config[key as keyof AppConfig]),
    );
    setConfig(next);
    // Hotkeys and the capture thread also write the config, so only the changed fields are sent over a fresh copy.
    const saved = await attempt(async () => api.saveConfig({ ...(await api.getConfig()), ...changed }));
    if (saved && seq === saveSeq.current) setConfig(saved);
    // Many labels are module constants, so another language needs a fresh start of the page.
    if (saved && saved.language !== currentLanguage()) window.location.reload();
  };

  const navigate = (nextRoute: RouteId, itemId?: string) => {
    setRoute(nextRoute);
    if (itemId) setSelectedItemId(itemId);
  };

  useEffect(() => {
    const seq = saveSeq.current;
    api.getConfig().then((cfg) => seq === saveSeq.current && setConfig(cfg));
  }, [route]);

  const section = ROUTE_SECTION[route];
  lastRoutes.current[section.id] = route;

  const railButton = (sec: NavSection) => {
    const Icon = sec.icon;
    return (
      <button
        key={sec.id}
        className={`rail-item ${section.id === sec.id ? 'active' : ''}`}
        onClick={() => navigate(lastRoutes.current[sec.id] ?? sec.routes[0].id)}
      >
        <Icon size={24} strokeWidth={1.7} />
        <span>{sec.label}</span>
      </button>
    );
  };

  const renderPage = () => {
    switch (route) {
      case 'snowman':
        return <SnowmanPage />;
      case 'stats':
        return <StatsPage />;
      case 'patterns':
        return <PatternsPage config={config} onUpdateConfig={updateConfig} />;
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
      case 'online_hub':
        return (
          <OnlineHubPage
            hasApiToken={Boolean(config.exbo_api_token.trim())}
            server={config.server}
            onNavigate={navigate}
          />
        );
      case 'settings':
        return (
          <SettingsPage
            config={config}
            onUpdateConfig={updateConfig}
            onOpenOnboarding={() => setWizardOpen(true)}
            onUpdateFound={setUpdateInfo}
          />
        );
      case 'diagnostics':
        return <DiagnosticsPage />;
    }
  };

  const winter = config.theme !== 'dark';

  return (
    <>
      <SnowfallCanvas enabled={config.snowfall_enabled} intensity={config.snowfall_intensity} />
      {winter && <Garland />}

      <div className="pda-shell">
        <nav className="pda-rail" aria-label={t('Разделы')}>
          {NAV_SECTIONS.map(railButton)}
          <div className="rail-spacer" />
          {winter && <NewYearCountdown />}
          {railButton(SETTINGS_SECTION)}
        </nav>

        <div className="pda-main">
          <header className="pda-topbar">
            {section.routes.length > 1 ? (
              <div className="section-tabs">
                {section.routes.map((r) => (
                  <button
                    key={r.id}
                    className={`section-tab ${r.id === route ? 'active' : ''}`}
                    aria-current={r.id === route ? 'page' : undefined}
                    onClick={() => navigate(r.id)}
                  >
                    {r.label}
                  </button>
                ))}
              </div>
            ) : (
              <h1>{section.label}</h1>
            )}

            <button className="search-trigger" onClick={() => setPaletteOpen(true)}>
              <Search size={17} />
              {t('Поиск')}
              <span className="pda-kbd">Ctrl K</span>
            </button>
          </header>

          <main className="pda-content">
            <div className="page">{renderPage()}</div>
          </main>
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
      <Toaster />
    </>
  );
}
export default App;
