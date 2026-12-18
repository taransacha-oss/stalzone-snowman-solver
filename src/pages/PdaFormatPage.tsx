import { useEffect, useState } from 'react';
import { Copy, Plus, Trash2 } from 'lucide-react';
import { api } from '../lib/ipc';

interface Segment {
  id: string;
  text: string;
  color: string;
}

const PALETTE = [
  { hex: '#e6ecf5', name: 'Белый' },
  { hex: '#d99a2b', name: 'Легендарный' },
  { hex: '#b07ce8', name: 'Мастер' },
  { hex: '#5496d6', name: 'Ветеран' },
  { hex: '#3ca374', name: 'Сталкер' },
  { hex: '#c84b4b', name: 'Тревога' },
  { hex: '#8592a6', name: 'Серый' },
];

export function PdaFormatPage() {
  const [segments, setSegments] = useState<Segment[]>([
    { id: '1', text: '[СЕВЕР] ', color: '#d99a2b' },
    { id: '2', text: 'Набор в клан · КВ по расписанию · ', color: '#e6ecf5' },
    { id: '3', text: 'Писать в ЛС КПК', color: '#3ca374' },
  ]);
  const [rawTagged, setRawTagged] = useState('');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api
      .formatPdaText(segments.map((s) => ({ text: s.text, color: s.color })))
      .then((res) => setRawTagged(res.raw_tagged));
  }, [segments]);

  const addSegment = (color = '#e6ecf5') => {
    setSegments((prev) => [...prev, { id: String(Date.now()), text: 'Новый фрагмент ', color }]);
  };

  return (
    <div className="split-main-side">
      <div className="pda-panel stack">
        <div className="pda-panel-header" style={{ marginBottom: 4 }}>
          <span className="pda-panel-title">Конструктор цветных фрагментов КПК</span>
          <button className="pda-btn sm accent" onClick={() => addSegment()}>
            <Plus size={13} strokeWidth={1.7} />
            Добавить блок
          </button>
        </div>

        <div className="row" style={{ gap: 6 }}>
          <span style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>Быстрая палитра:</span>
          {PALETTE.map((c) => (
            <button
              key={c.hex}
              className="pda-btn sm"
              onClick={() => addSegment(c.hex)}
              title={`Добавить блок цвета ${c.name}`}
            >
              <span
                style={{
                  width: 10,
                  height: 10,
                  borderRadius: 1,
                  background: c.hex,
                  display: 'inline-block',
                }}
              />
              {c.name}
            </button>
          ))}
        </div>

        <div className="stack" style={{ gap: 7 }}>
          {segments.map((seg) => (
            <div
              key={seg.id}
              className="row"
              style={{
                padding: 8,
                background: 'var(--bg)',
                border: '1px solid var(--border)',
                borderRadius: 'var(--radius)',
              }}
            >
              <input
                type="color"
                value={seg.color}
                onChange={(e) =>
                  setSegments((prev) => prev.map((x) => (x.id === seg.id ? { ...x, color: e.target.value } : x)))
                }
                style={{ width: 32, height: 28, border: 'none', background: 'transparent', cursor: 'pointer' }}
              />
              <input
                className="pda-input"
                style={{ flex: 1 }}
                value={seg.text}
                onChange={(e) =>
                  setSegments((prev) => prev.map((x) => (x.id === seg.id ? { ...x, text: e.target.value } : x)))
                }
              />
              <button
                className="pda-btn icon-only sm danger"
                disabled={segments.length <= 1}
                onClick={() => setSegments((prev) => prev.filter((x) => x.id !== seg.id))}
              >
                <Trash2 size={12} strokeWidth={1.6} />
              </button>
            </div>
          ))}
        </div>
      </div>

      <div className="stack">
        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">Предпросмотр в КПК STALZONE</span>
          </div>
          <div
            style={{
              padding: '14px 16px',
              background: '#090c10',
              border: '1px solid var(--border)',
              borderRadius: 'var(--radius)',
              fontSize: 13.5,
              lineHeight: 1.55,
              minHeight: 84,
            }}
          >
            {segments.map((s) => (
              <span key={s.id} style={{ color: s.color }}>
                {s.text}
              </span>
            ))}
          </div>
        </div>

        <div className="pda-panel stack">
          <div className="pda-panel-header" style={{ marginBottom: 4 }}>
            <span className="pda-panel-title">Готовый код с тегами</span>
            <button
              className="pda-btn sm primary"
              onClick={() => {
                navigator.clipboard?.writeText(rawTagged);
                setCopied(true);
                setTimeout(() => setCopied(false), 1400);
              }}
            >
              <Copy size={12} strokeWidth={1.7} />
              {copied ? 'Скопировано' : 'Копировать'}
            </button>
          </div>
          <textarea className="pda-textarea mono" rows={5} readOnly value={rawTagged} />
        </div>
      </div>
    </div>
  );
}
