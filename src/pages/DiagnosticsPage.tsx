import { useEffect, useState } from 'react';
import { Activity, AlertTriangle, Bug, CheckCircle2, ExternalLink, RefreshCw } from 'lucide-react';
import { api } from '../lib/ipc';
import type { DiagnosticsResult, MemoryStats } from '../types/ipc';

export function DiagnosticsPage() {
  const [diag, setDiag] = useState<DiagnosticsResult | null>(null);
  const [mem, setMem] = useState<MemoryStats | null>(null);
  const [desc, setDesc] = useState('');
  const [report, setReport] = useState<{ zip_path: string; issue_url: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = async () => {
    setBusy(true);
    try {
      const [d, m] = await Promise.all([api.runDiagnostics(), api.getMemoryStats()]);
      setDiag(d);
      setMem(m);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    refresh();
  }, []);

  return (
    <div className="stack">
      <div className="row-between">
        <div className="row">
          <Activity size={16} strokeWidth={1.6} style={{ color: 'var(--accent)' }} />
          <span style={{ fontWeight: 600 }}>Диагностика системы и телеметрия памяти</span>
        </div>
        <button className="pda-btn sm" disabled={busy} onClick={refresh}>
          <RefreshCw size={13} strokeWidth={1.6} />
          Обновить проверки
        </button>
      </div>

      {mem && (
        <div className="pda-kpi-grid">
          <div className="pda-kpi">
            <div className="pda-kpi-label">Потребление RAM процесса</div>
            <div className="pda-kpi-value" style={{ color: 'var(--ok)' }}>
              {mem.process_rss_mb.toFixed(1)} МБ
            </div>
            <div className="pda-kpi-sub mono">Нативный Rust-хост</div>
          </div>
          <div className="pda-kpi">
            <div className="pda-kpi-label">Загрузка базы EXBO</div>
            <div className="pda-kpi-value">{mem.db_loaded_ms.toFixed(1)} мс</div>
            <div className="pda-kpi-sub mono">Сжатый zstd-снимок</div>
          </div>
          <div className="pda-kpi">
            <div className="pda-kpi-label">WebView2 Карты Зоны</div>
            <div className="pda-kpi-value">{mem.map_engine_loaded ? 'Загружен' : 'Выгружен'}</div>
            <div className="pda-kpi-sub mono">Lazy Init on Alt+M</div>
          </div>
          <div className="pda-kpi">
            <div className="pda-kpi-label">Состояние CV-захвата</div>
            <div className="pda-kpi-value">{mem.capture_sleeping ? 'Сон (0%)' : 'Активен'}</div>
            <div className="pda-kpi-sub mono">Пассивный GDI BitBlt</div>
          </div>
        </div>
      )}

      <div className="split-main-side">
        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">Пассивные проверки Win32 / WDA / EXBO DB</span>
          </div>
          <div className="stack" style={{ gap: 6 }}>
            {(diag?.checks ?? []).map((chk) => (
              <div
                key={chk.id}
                className="row-between"
                style={{
                  padding: '8px 10px',
                  background: 'var(--bg)',
                  border: '1px solid var(--border)',
                  borderRadius: 'var(--radius)',
                }}
              >
                <div className="row">
                  {chk.status === 'ok' ? (
                    <CheckCircle2 size={15} strokeWidth={1.7} style={{ color: 'var(--ok)' }} />
                  ) : (
                    <AlertTriangle size={15} strokeWidth={1.7} style={{ color: 'var(--gold)' }} />
                  )}
                  <div>
                    <div style={{ fontWeight: 600, fontSize: 12.5 }}>{chk.label}</div>
                    <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>{chk.detail}</div>
                  </div>
                </div>
                <span className={`pda-tag ${chk.status === 'ok' ? 'ok' : chk.status === 'warn' ? 'gold' : 'danger'}`}>
                  {chk.status.toUpperCase()}
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">
              <Bug size={14} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
              Создать очищенный баг-репорт
            </span>
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', lineHeight: 1.5 }}>
            Архив диагностики автоматически вырезает имя пользователя Windows, пути профилей и токен EXBO API перед сохранением.
          </div>
          <textarea
            className="pda-textarea"
            rows={4}
            value={desc}
            onChange={(e) => setDesc(e.target.value)}
            placeholder="Опишите проблему или шаги воспроизведения..."
          />
          <div className="row">
            <button
              className="pda-btn primary"
              onClick={async () => {
                setReport(await api.createBugReport(desc));
              }}
            >
              <Bug size={13} strokeWidth={1.7} />
              Собрать ZIP-архив логов
            </button>
            {report && (
              <button className="pda-btn accent" onClick={() => api.openExternalUrl(report.issue_url)}>
                <ExternalLink size={13} strokeWidth={1.6} />
                Открыть GitHub Issue
              </button>
            )}
          </div>
          {report && (
            <div className="pda-tag ok mono" style={{ padding: '7px 10px', whiteSpace: 'normal' }}>
              Архив создан: {report.zip_path}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
