import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { loadLanguage } from './lib/i18n';
import { api } from './lib/ipc';
import './styles/pda.css';

async function start() {
  const config = await api.getConfig().catch(() => null);
  await loadLanguage(config?.language ?? 'ru');
  // Labels are read when the screens are imported, so that has to wait for the language.
  const { App } = await import('./App');
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
}

start();
