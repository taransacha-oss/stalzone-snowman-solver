import { AlertTriangle, CheckCircle2, CircleX } from 'lucide-react';
import { t } from '../lib/i18n';
import type { DiagnosticCheck } from '../types/ipc';

const STATUS = {
  ok: { icon: CheckCircle2, color: 'var(--ok)', text: t('В порядке') },
  warn: { icon: AlertTriangle, color: 'var(--gold)', text: t('Обрати внимание') },
  error: { icon: CircleX, color: 'var(--danger)', text: t('Ошибка') },
};

export function Checks({ checks }: { checks: DiagnosticCheck[] }) {
  return (
    <div className="stack tight">
      {checks.map((c) => {
        const { icon: Icon, color, text } = STATUS[c.status];
        return (
          <div key={c.id} className="tile" style={{ cursor: 'default' }}>
            <Icon size={21} color={color} aria-label={text} style={{ flexShrink: 0 }} />
            <span className="grow">
              <span style={{ display: 'block', fontWeight: 600 }}>{c.label}</span>
              <span className="small muted">{c.detail}</span>
            </span>
          </div>
        );
      })}
    </div>
  );
}
