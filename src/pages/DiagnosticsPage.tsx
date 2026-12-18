import { useCallback, useEffect, useState } from 'react';
import { Bug, ExternalLink, RefreshCw } from 'lucide-react';
import { Checks } from '../components/Checks';
import { attempt, fmt, Kpi } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';
import type { DiagnosticsResult, MemoryStats } from '../types/ipc';

export function DiagnosticsPage() {
  const [diag, setDiag] = useState<DiagnosticsResult | null>(null);
  const [mem, setMem] = useState<MemoryStats | null>(null);
  const [text, setText] = useState('');
  const [report, setReport] = useState<{ zip_path: string; issue_url: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    setBusy(true);
    const res = await attempt(() => Promise.all([api.runDiagnostics(), api.getMemoryStats()]));
    if (res) {
      setDiag(res[0]);
      setMem(res[1]);
    }
    setBusy(false);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  return (
    <div className="split-main-side">
      <div className="pda-panel stack">
        <div className="pda-panel-header">
          <span className="pda-panel-title">{t('Проверка')}</span>
          <button className="pda-btn ghost sm" disabled={busy} onClick={refresh}>
            <RefreshCw size={15} />
            {t('Проверить снова')}
          </button>
        </div>
        <Checks checks={diag?.checks ?? []} />
      </div>

      <div className="stack">
        {mem && (
          <div className="grid-2" style={{ gap: 12, gridTemplateColumns: '1fr 1fr' }}>
            <Kpi label={t('Память')} value={t('{0} МБ', fmt(mem.process_rss_mb))} />
            <Kpi label={t('Слежение')} value={mem.capture_sleeping ? t('Спит') : t('Работает')} />
          </div>
        )}
        <div className="pda-panel stack">
          <span className="pda-panel-title">{t('Сообщить об ошибке')}</span>
          <textarea
            className="pda-textarea"
            rows={5}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t('Что случилось и что ты делал перед этим')}
          />
          <button
            className="pda-btn primary"
            onClick={async () => {
              const res = await attempt(() => api.createBugReport(text));
              if (res) setReport(res);
            }}
          >
            <Bug size={16} />
            {t('Собрать отчёт')}
          </button>
          {report ? (
            <>
              <div className="small selectable" style={{ overflowWrap: 'anywhere' }}>
                {t('Готово: {0}', report.zip_path)}
              </div>
              <button className="pda-btn" onClick={() => api.openExternalUrl(report.issue_url)}>
                <ExternalLink size={16} />
                {t('Открыть форму на GitHub')}
              </button>
            </>
          ) : (
            <span className="small dim">{t('Имя пользователя и токен в отчёт не попадут.')}</span>
          )}
        </div>
      </div>
    </div>
  );
}
