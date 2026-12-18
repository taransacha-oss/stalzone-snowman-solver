import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { CheckCircle2, Info, Minus, MoreHorizontal, Plus, X, type LucideIcon } from 'lucide-react';
import { t } from '../lib/i18n';

type Tone = 'ok' | 'gold' | 'danger' | 'accent';

const TONE_COLOR: Record<Tone, string> = {
  ok: 'var(--ok)',
  gold: 'var(--gold)',
  danger: 'var(--danger)',
  accent: 'var(--accent)',
};

// --- Toasts ---

interface Toast {
  id: number;
  text: string;
  tone: 'ok' | 'info' | 'danger';
}

let toastSeq = 0;
let pushToast: ((t: Toast) => void) | null = null;

export function toast(text: string, tone: Toast['tone'] = 'ok') {
  pushToast?.({ id: ++toastSeq, text, tone });
}

/** Runs a backend call and shows its error instead of losing it. */
export async function attempt<T>(work: () => Promise<T>): Promise<T | undefined> {
  try {
    return await work();
  } catch (err) {
    toast(String(err).replace(/^Error:\s*/, ''), 'danger');
    return undefined;
  }
}

export function Toaster() {
  const [items, setItems] = useState<Toast[]>([]);

  useEffect(() => {
    pushToast = (t) => {
      setItems((prev) => [...prev.slice(-2), t]);
      setTimeout(() => setItems((prev) => prev.filter((x) => x.id !== t.id)), t.tone === 'danger' ? 6000 : 2800);
    };
    return () => {
      pushToast = null;
    };
  }, []);

  return (
    <div className="toasts" role="status">
      {items.map((t) => (
        <div key={t.id} className="toast">
          {t.tone === 'ok' ? (
            <CheckCircle2 size={17} color="var(--ok)" />
          ) : (
            <Info size={17} color={t.tone === 'danger' ? 'var(--danger)' : 'var(--frost)'} />
          )}
          {t.text}
        </div>
      ))}
    </div>
  );
}

// --- Controls ---

interface TabsProps<T extends string | number> {
  value: T;
  options: ReadonlyArray<{ id: T; label: ReactNode; title?: string }>;
  onChange: (id: T) => void;
}

export function Tabs<T extends string | number>({ value, options, onChange }: TabsProps<T>) {
  return (
    <div className="pda-tabs">
      {options.map((o) => (
        <button
          key={o.id}
          className={`pda-tab ${value === o.id ? 'active' : ''}`}
          aria-pressed={value === o.id}
          title={o.title}
          onClick={() => onChange(o.id)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

interface SwitchProps {
  checked: boolean;
  label: string;
  hint?: string;
  onChange: (next: boolean) => void;
}

export function Switch({ checked, label, hint, onChange }: SwitchProps) {
  return (
    <button className="pda-switch" role="switch" aria-checked={checked} onClick={() => onChange(!checked)}>
      <span>
        {label}
        {hint && <small>{hint}</small>}
      </span>
      <span className={`pda-switch-track ${checked ? 'on' : ''}`}>
        <span className="pda-switch-thumb" />
      </span>
    </button>
  );
}

interface NumberFieldProps {
  label?: string;
  /** Puts the label on the same line. */
  inline?: boolean;
  value: number;
  min?: number;
  max?: number;
  step?: number;
  width?: number | string;
  onChange: (next: number) => void;
}

export function NumberField({ label, inline, value, min = 0, max = Infinity, step = 1, width, onChange }: NumberFieldProps) {
  const [draft, setDraft] = useState<string | null>(null);
  const clamp = (n: number) => Math.min(max, Math.max(min, Number(n.toFixed(4))));

  const field = (
    <div className="stepper" style={{ width }}>
      <button tabIndex={-1} aria-label={t('Меньше')} onClick={() => onChange(clamp(value - step))}>
        <Minus size={14} />
      </button>
      <input
        inputMode="decimal"
        value={draft ?? String(value)}
        aria-label={label}
        onFocus={(e) => e.target.select()}
        onChange={(e) => {
          const text = e.target.value.replace(',', '.');
          setDraft(text);
          const n = Number(text);
          // Values below the minimum are usually half-typed, so they wait for blur.
          if (text.trim() !== '' && Number.isFinite(n) && n >= min && n <= max) onChange(n);
        }}
        onBlur={() => {
          if (draft !== null) {
            const n = Number(draft);
            onChange(clamp(draft.trim() !== '' && Number.isFinite(n) ? n : value));
          }
          setDraft(null);
        }}
      />
      <button tabIndex={-1} aria-label={t('Больше')} onClick={() => onChange(clamp(value + step))}>
        <Plus size={14} />
      </button>
    </div>
  );

  if (!label) return field;
  if (inline) {
    return (
      <div className="row-between" style={{ flexWrap: 'nowrap', gap: 8 }}>
        <span className="small muted">{label}</span>
        {field}
      </div>
    );
  }
  return (
    <div>
      <span className="pda-label">{label}</span>
      {field}
    </div>
  );
}

interface SliderProps {
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  format?: (v: number) => string;
  onChange: (next: number) => void;
}

export function Slider({ label, value, min, max, step = 1, format = String, onChange }: SliderProps) {
  const fill = ((value - min) / (max - min)) * 100;
  return (
    <label style={{ display: 'block' }}>
      <span className="row-between">
        <span className="small muted">{label}</span>
        <b className="mono">{format(value)}</b>
      </span>
      <input
        type="range"
        className="pda-range"
        min={min}
        max={max}
        step={step}
        value={value}
        style={{ '--fill': `${fill}%` } as CSSProperties}
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </label>
  );
}

/** Asks for a second click before doing something that cannot be undone. */
export function ConfirmButton({
  label,
  confirmLabel = t('Точно?'),
  icon: Icon,
  className = '',
  onConfirm,
}: {
  label?: string;
  confirmLabel?: string;
  icon: LucideIcon;
  className?: string;
  onConfirm: () => void;
}) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return;
    const t = setTimeout(() => setArmed(false), 3000);
    return () => clearTimeout(t);
  }, [armed]);

  return (
    <button
      className={`pda-btn ${armed ? 'danger' : 'ghost'} ${label || armed ? '' : 'icon-only'} ${className}`}
      title={label ?? t('Удалить')}
      onClick={(e) => {
        e.stopPropagation();
        if (armed) onConfirm();
        setArmed(!armed);
      }}
    >
      <Icon size={16} />
      {armed ? confirmLabel : label}
    </button>
  );
}

export interface MenuAction {
  label: string;
  icon: LucideIcon;
  kbd?: string;
  onClick: () => void;
}

export function MoreMenu({ actions }: { actions: MenuAction[] }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !ref.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', close);
    };
  }, [open]);

  return (
    <div ref={ref} style={{ position: 'relative' }}>
      <button className="pda-btn icon-only" title={t('Ещё')} aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <MoreHorizontal size={18} />
      </button>
      {open && (
        <div className="menu">
          {actions.map((a) => (
            <button
              key={a.label}
              onClick={() => {
                setOpen(false);
                a.onClick();
              }}
            >
              <a.icon size={17} color="var(--text-muted)" />
              {a.label}
              {a.kbd && <span className="pda-kbd">{a.kbd}</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// --- Blocks ---

export function Kpi({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: Tone }) {
  return (
    <div className="pda-kpi">
      <div className="pda-kpi-label">{label}</div>
      <div className="pda-kpi-value" style={tone ? { color: TONE_COLOR[tone] } : undefined}>
        {value}
      </div>
      {sub && <div className="pda-kpi-sub">{sub}</div>}
    </div>
  );
}

export function Empty({ icon: Icon, children }: { icon: LucideIcon; children: ReactNode }) {
  return (
    <div className="empty">
      <Icon size={34} strokeWidth={1.4} />
      <div>{children}</div>
    </div>
  );
}

interface ModalProps {
  title: ReactNode;
  width?: number;
  onClose: () => void;
  footer?: ReactNode;
  children: ReactNode;
}

export function Modal({ title, width = 620, onClose, footer, children }: ModalProps) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div
      className="pda-modal-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="pda-modal" role="dialog" aria-modal="true" style={{ maxWidth: width }}>
        <div className="pda-modal-header">
          <div className="pda-modal-title">{title}</div>
          <button className="pda-btn ghost icon-only sm" onClick={onClose} title={t('Закрыть')}>
            <X size={18} />
          </button>
        </div>
        <div className="pda-modal-body">{children}</div>
        {footer && <div className="pda-modal-footer">{footer}</div>}
      </div>
    </div>
  );
}

export { fmt, plural, signed } from '../lib/i18n';
