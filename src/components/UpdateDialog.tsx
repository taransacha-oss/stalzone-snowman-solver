import { useEffect, useState } from 'react';
import { ArrowDownToLine, CheckCircle2, ShieldCheck, X } from 'lucide-react';
import { api, subscribeEvent, type UpdateProgress } from '../lib/ipc';
import type { UpdateInfo } from '../types/ipc';

interface UpdateDialogProps {
  info: UpdateInfo | null;
  onClose: () => void;
  onSkipVersion: (version: string) => void;
}

export function UpdateDialog({ info, onClose, onSkipVersion }: UpdateDialogProps) {
  const [downloading, setDownloading] = useState(false);
  const [progress, setProgress] = useState<UpdateProgress | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!info) return;
    let unlisten: (() => void) | null = null;
    subscribeEvent<UpdateProgress>('update:progress', (p) => {
      setProgress(p);
    }).then((fn) => {
      unlisten = fn;
    });
    return () => {
      if (unlisten) unlisten();
    };
  }, [info]);

  if (!info) return null;

  const handleDownload = async () => {
    setError('');
    setDownloading(true);
    setProgress({ downloaded_bytes: 0, total_bytes: info.size_bytes, percent: 5, stage: 'downloading' });
    try {
      const archivePath = await api.downloadUpdate(info);
      setProgress({
        downloaded_bytes: info.size_bytes,
        total_bytes: info.size_bytes,
        percent: 100,
        stage: 'ready',
        message: 'SHA256 проверен. Запуск обновления...',
      });
      await api.applyUpdate(archivePath);
    } catch (err) {
      setError(String(err));
      setDownloading(false);
    }
  };

  return (
    <div className="pda-modal-backdrop">
      <div className="pda-modal" style={{ maxWidth: 560 }}>
        <div className="pda-modal-header">
          <div className="row">
            <ArrowDownToLine size={16} strokeWidth={1.6} style={{ color: 'var(--gold)' }} />
            <span style={{ fontWeight: 600, fontSize: 13.5 }}>Доступно обновление STALZONE MASTER</span>
          </div>
          <button className="pda-btn icon-only sm" onClick={onClose} disabled={downloading}>
            <X size={14} strokeWidth={1.6} />
          </button>
        </div>

        <div className="pda-modal-body stack">
          <div className="row-between" style={{ padding: '10px 12px', background: 'var(--bg)', border: '1px solid var(--border)', borderRadius: 'var(--radius)' }}>
            <div>
              <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>Переход версии</div>
              <div className="mono" style={{ fontSize: 15, fontWeight: 700, marginTop: 2 }}>
                v{info.current_version} <span style={{ color: 'var(--text-dim)' }}>-&gt;</span>{' '}
                <span style={{ color: 'var(--gold-bright)' }}>v{info.latest_version}</span>
              </div>
            </div>
            <div style={{ textAlign: 'right' }}>
              <div style={{ fontSize: 11, color: 'var(--text-muted)' }}>Размер пакета</div>
              <div className="mono" style={{ fontSize: 12.5 }}>
                {info.size_bytes > 0 ? `${(info.size_bytes / (1024 * 1024)).toFixed(1)} МиБ` : 'Portable ZIP'}
              </div>
            </div>
          </div>

          <div>
            <div className="pda-label">Список изменений</div>
            <pre
              className="selectable"
              style={{
                background: 'var(--bg)',
                border: '1px solid var(--border)',
                borderRadius: 'var(--radius)',
                padding: '10px 12px',
                maxHeight: 200,
                overflowY: 'auto',
                whiteSpace: 'pre-wrap',
                fontFamily: 'var(--font-sans)',
                fontSize: 12,
                color: 'var(--text)',
                lineHeight: 1.5,
              }}
            >
              {info.release_notes || 'Улучшения производительности, исправления и актуализация базы EXBO.'}
            </pre>
          </div>

          <div
            className="row"
            style={{
              padding: '8px 10px',
              background: 'var(--ok-dim)',
              border: '1px solid rgba(60, 163, 116, 0.35)',
              borderRadius: 'var(--radius)',
              fontSize: 11.5,
              color: 'var(--text)',
            }}
          >
            <ShieldCheck size={15} strokeWidth={1.6} style={{ color: 'var(--ok)', flexShrink: 0 }} />
            <span>
              Контрольная сумма <span className="mono">SHA256SUMS.txt</span> проверяется автоматически. Пользовательская папка{' '}
              <span className="mono">data/</span> (настройки, статистика, сборки) сохраняется полностью.
            </span>
          </div>

          {progress && (
            <div className="stack" style={{ gap: 6 }}>
              <div className="row-between" style={{ fontSize: 11.5 }}>
                <span style={{ color: 'var(--text-muted)' }}>
                  {progress.message ||
                    (progress.stage === 'verifying'
                      ? 'Проверка SHA256...'
                      : progress.stage === 'ready'
                        ? 'Готово к установке'
                        : 'Загрузка релиза...')}
                </span>
                <span className="mono">{Math.round(progress.percent)}%</span>
              </div>
              <div className="pda-bar-track" style={{ height: 8 }}>
                <div
                  className="pda-bar-fill"
                  style={{
                    width: `${Math.min(100, Math.max(0, progress.percent))}%`,
                    background: progress.stage === 'ready' ? 'var(--ok)' : 'var(--gold)',
                  }}
                />
              </div>
            </div>
          )}

          {error && (
            <div className="pda-tag danger" style={{ padding: '7px 10px', whiteSpace: 'normal' }}>
              Ошибка загрузки: {error}
            </div>
          )}
        </div>

        <div className="pda-modal-footer">
          <button
            className="pda-btn"
            disabled={downloading}
            onClick={() => {
              onSkipVersion(info.latest_version);
              onClose();
            }}
          >
            Пропустить версию
          </button>
          <button className="pda-btn" disabled={downloading} onClick={onClose}>
            Отложить
          </button>
          <button className="pda-btn primary" disabled={downloading} onClick={handleDownload}>
            {progress?.stage === 'ready' ? (
              <>
                <CheckCircle2 size={14} strokeWidth={1.8} />
                Установка...
              </>
            ) : (
              <>
                <ArrowDownToLine size={14} strokeWidth={1.8} />
                Скачать сейчас
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
