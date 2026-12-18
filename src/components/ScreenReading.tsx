import { Eye, Hand, type LucideIcon } from 'lucide-react';
import { t } from '../lib/i18n';
import { Modal } from './ui';

/** What reading the screen means, in plain words. Shown wherever it can be turned on. */
export function ScreenReadingNote() {
  return (
    <div className="stack small muted" style={{ gap: 8 }}>
      <span>
        {t('Программа делает снимки окна игры и узнаёт по ним открытые ячейки. Она не читает память игры, не меняет её файлы и ничего не нажимает за тебя.')}
      </span>
      <span>
        {t('Но официального ответа EXBO о таких программах нет, поэтому обещать, что за это никогда не накажут, нельзя. Без риска работает ручной ввод: ячейки отмечаешь ты сам.')}
      </span>
    </div>
  );
}

const OPTIONS: ReadonlyArray<{ manual: boolean; icon: LucideIcon; label: string; hint: string }> = [
  { manual: true, icon: Hand, label: t('Отмечаю сам'), hint: t('Программа не смотрит на игру') },
  { manual: false, icon: Eye, label: t('Читать с экрана'), hint: t('Подсказки появляются поверх игры') },
];

/** Choice between marking cells by hand and reading the screen. */
export function ScreenReadingChoice({ manual, onChange }: { manual: boolean; onChange: (manual: boolean) => void }) {
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div className="grid-2" style={{ gap: 10, gridTemplateColumns: '1fr 1fr' }} role="radiogroup">
        {OPTIONS.map((o) => (
          <button
            key={o.label}
            role="radio"
            aria-checked={manual === o.manual}
            className={`tile ${manual === o.manual ? 'active' : ''}`}
            onClick={() => onChange(o.manual)}
          >
            <o.icon size={22} strokeWidth={1.7} color="var(--accent)" style={{ flexShrink: 0 }} />
            <span className="grow">
              <span style={{ display: 'block', fontWeight: 600 }}>{o.label}</span>
              <span className="small dim">{o.hint}</span>
            </span>
          </button>
        ))}
      </div>
      <ScreenReadingNote />
    </div>
  );
}

export function ScreenReadingDialog({ onConfirm, onClose }: { onConfirm: () => void; onClose: () => void }) {
  return (
    <Modal
      title={t('Читать поле с экрана?')}
      width={520}
      onClose={onClose}
      footer={
        <>
          <button className="pda-btn ghost" onClick={onClose}>
            {t('Оставить ручной ввод')}
          </button>
          <button
            className="pda-btn primary"
            onClick={() => {
              onConfirm();
              onClose();
            }}
          >
            {t('Включить')}
          </button>
        </>
      }
    >
      <ScreenReadingNote />
    </Modal>
  );
}
