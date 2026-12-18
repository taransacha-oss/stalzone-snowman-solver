import { useEffect, useState } from 'react';
import { ArrowDownToLine } from 'lucide-react';
import { t } from '../lib/i18n';
import { api, subscribeEvent, type UpdateProgress } from '../lib/ipc';
import type { UpdateInfo } from '../types/ipc';
import { fmt, Modal } from './ui';

interface UpdateDialogProps {
  info: UpdateInfo | null;
  onClose: () => void;
  onSkipVersion: (version: string) => void;
}

const STAGES: Record<UpdateProgress['stage'], string> = {
  downloading: t('Скачиваю'),
  verifying: t('Проверяю файл'),
  ready: t('Устанавливаю, программа перезапустится'),
  error: t('Ошибка'),
};

/** Release notes are Markdown. Only the marks that hurt reading are removed. */
const plainNotes = (md: string) =>
  md
    .replace(/^#{1,6}\s*/gm, '')
    .replace(/\*\*|`/g, '')
    .replace(/^\s*[-*]\s+/gm, '• ')
    .trim();

export function UpdateDialog({ info, onClose, onSkipVersion }: UpdateDialogProps) {
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<UpdateProgress | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!info) return;
    let unlisten: (() => void) | null = null;
    let disposed = false;
    subscribeEvent<UpdateProgress>('update:progress', setProgress).then((fn) => {
      if (disposed) fn();
      else unlisten = fn;
    });
    return () => {
      disposed = true;
      unlisten?.();
    };
  }, [info]);

  if (!info) return null;

  const install = async () => {
    setError('');
    setBusy(true);
    try {
      const archive = await api.downloadUpdate(info);
      setProgress({ downloaded_bytes: info.size_bytes, total_bytes: info.size_bytes, percent: 100, stage: 'ready' });
      await api.applyUpdate(archive);
    } catch (err) {
      setError(String(err));
      setProgress(null);
      setBusy(false);
    }
  };

  return (
    <Modal
      title={t('Вышла версия {0}', info.latest_version)}
      width={540}
      onClose={() => !busy && onClose()}
      footer={
        <>
          <button
            className="pda-btn ghost"
            disabled={busy}
            onClick={() => {
              onSkipVersion(info.latest_version);
              onClose();
            }}
          >
            {t('Пропустить')}
          </button>
          <button className="pda-btn primary" disabled={busy} onClick={install}>
            <ArrowDownToLine size={17} />
            {t('Обновить')}
            {info.size_bytes > 0 && t(' ({0} МБ)', fmt(info.size_bytes / 1048576, 1))}
          </button>
        </>
      }
    >
      <div className="stack">
        {info.release_notes && (
          <div className="muted selectable" style={{ maxHeight: 260, overflowY: 'auto', whiteSpace: 'pre-wrap', lineHeight: 1.55 }}>
            {plainNotes(info.release_notes)}
          </div>
        )}
        {progress ? (
          <div>
            <div className="row-between" style={{ marginBottom: 8 }}>
              <span>{STAGES[progress.stage]}</span>
              <b className="mono">{Math.round(progress.percent)}%</b>
            </div>
            <div className="pda-bar-track">
              <div className="pda-bar-fill" style={{ width: `${Math.min(100, Math.max(0, progress.percent))}%` }} />
            </div>
          </div>
        ) : (
          <span className="small dim">{t('Настройки, статистика и сборки сохранятся.')}</span>
        )}
        {error && <div className="notice danger">{error}</div>}
      </div>
    </Modal>
  );
}
