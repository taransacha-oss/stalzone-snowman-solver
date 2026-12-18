import { useEffect, useState } from 'react';
import { Copy, Plus, X } from 'lucide-react';
import { attempt, toast } from '../components/ui';
import { t } from '../lib/i18n';
import { api } from '../lib/ipc';

interface Segment {
  id: string;
  text: string;
  color: string;
}

const PALETTE = [
  { hex: '#e6ecf5', name: t('Белый') },
  { hex: '#d99a2b', name: t('Золотой') },
  { hex: '#b07ce8', name: t('Фиолетовый') },
  { hex: '#5496d6', name: t('Синий') },
  { hex: '#3ca374', name: t('Зелёный') },
  { hex: '#c84b4b', name: t('Красный') },
  { hex: '#8592a6', name: t('Серый') },
];

export function PdaFormatPage() {
  const [segments, setSegments] = useState<Segment[]>([
    { id: '1', text: t('[СЕВЕР] '), color: '#d99a2b' },
    { id: '2', text: t('Набор в клан, КВ по расписанию. '), color: '#e6ecf5' },
    { id: '3', text: t('Пиши в ЛС'), color: '#3ca374' },
  ]);
  const [tagged, setTagged] = useState('');

  useEffect(() => {
    let cancelled = false;
    attempt(() => api.formatPdaText(segments.map(({ text, color }) => ({ text, color })))).then(
      (r) => !cancelled && r && setTagged(r.raw_tagged),
    );
    return () => {
      cancelled = true;
    };
  }, [segments]);

  const patch = (id: string, next: Partial<Segment>) =>
    setSegments((prev) => prev.map((s) => (s.id === id ? { ...s, ...next } : s)));

  return (
    <div className="split-main-side">
      <div className="pda-panel stack tight">
        {segments.map((seg) => (
          <div key={seg.id} className="row nowrap">
            <input
              type="color"
              aria-label={t('Свой цвет')}
              value={seg.color}
              onChange={(e) => patch(seg.id, { color: e.target.value })}
              style={{ width: 38, height: 38, flexShrink: 0, border: 'none', background: 'none', cursor: 'pointer' }}
            />
            <input
              className="pda-input grow"
              aria-label={t('Текст')}
              style={{ color: seg.color }}
              value={seg.text}
              onChange={(e) => patch(seg.id, { text: e.target.value })}
            />
            <button
              className="pda-btn ghost icon-only"
              title={t('Убрать')}
              disabled={segments.length <= 1}
              onClick={() => setSegments((prev) => prev.filter((s) => s.id !== seg.id))}
            >
              <X size={17} />
            </button>
          </div>
        ))}
        <div className="row" style={{ marginTop: 6 }}>
          <Plus size={17} color="var(--text-dim)" />
          {PALETTE.map((c) => (
            <button
              key={c.hex}
              title={t('Добавить: {0}', c.name.toLowerCase())}
              aria-label={t('Добавить текст, цвет {0}', c.name.toLowerCase())}
              onClick={() => setSegments((prev) => [...prev, { id: String(Date.now()), text: t('Текст '), color: c.hex }])}
              style={{ width: 30, height: 30, borderRadius: '50%', border: 'none', background: c.hex }}
            />
          ))}
        </div>
      </div>

      <div className="pda-panel stack">
        <div className="selectable" style={{ minHeight: 110, fontSize: 16, lineHeight: 1.6, overflowWrap: 'anywhere' }}>
          {segments.map((s) => (
            <span key={s.id} style={{ color: s.color }}>
              {s.text}
            </span>
          ))}
        </div>
        <button
          className="pda-btn primary"
          onClick={async () => {
            await navigator.clipboard.writeText(tagged);
            toast(t('Скопировано, вставь в КПК'));
          }}
        >
          <Copy size={16} />
          {t('Скопировать для КПК')}
        </button>
      </div>
    </div>
  );
}
