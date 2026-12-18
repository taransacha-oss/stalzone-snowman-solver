import { useEffect, useMemo, useState } from 'react';
import { TreePine } from 'lucide-react';
import { pluralWord, t } from '../lib/i18n';

const BULBS = ['#ff8d42', '#f0bf4c', '#f2636f', '#4fc38d', '#a5d3e8'];
const SPAN = 132;

/** A string of small lights along the top edge of the window. */
export function Garland() {
  const [width, setWidth] = useState(window.innerWidth);
  useEffect(() => {
    const onResize = () => setWidth(window.innerWidth);
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);

  const { wire, bulbs } = useMemo(() => {
    const spans = Math.ceil(width / SPAN);
    let d = 'M 0 0';
    const list: Array<{ x: number; y: number; color: string; delay: number }> = [];
    for (let i = 0; i < spans; i++) {
      const x0 = i * SPAN;
      d += ` Q ${x0 + SPAN / 2} 24 ${x0 + SPAN} 0`;
      [0.22, 0.5, 0.78].forEach((part, k) => {
        const n = i * 3 + k;
        list.push({
          x: x0 + SPAN * part,
          y: 2 * part * (1 - part) * 24,
          color: BULBS[n % BULBS.length],
          delay: (n * 0.73) % 4.2,
        });
      });
    }
    return { wire: d, bulbs: list };
  }, [width]);

  return (
    <svg className="garland" width={width} height={30} aria-hidden="true">
      <path className="wire" d={wire} />
      {bulbs.map((b, i) => (
        <g key={i} className="bulb" style={{ animationDelay: `-${b.delay}s` }}>
          <ellipse cx={b.x} cy={b.y + 6} rx={7} ry={8} fill={b.color} opacity={0.16} />
          <ellipse cx={b.x} cy={b.y + 5.5} rx={2.6} ry={4} fill={b.color} />
        </g>
      ))}
    </svg>
  );
}

export function NewYearCountdown() {
  const now = new Date();
  const newYear = new Date(now.getFullYear() + 1, 0, 1);
  const days = Math.ceil((newYear.getTime() - now.getTime()) / 86_400_000);

  if (now.getMonth() === 0 && now.getDate() <= 14) {
    return (
      <div className="countdown">
        <TreePine size={22} strokeWidth={1.7} />
        {t('С Новым годом!')}
      </div>
    );
  }
  if (days > 45) return null;
  return (
    <div className="countdown">
      <TreePine size={22} strokeWidth={1.7} />
      <b>{days}</b>
      {pluralWord(days, 'день до НГ', 'дня до НГ', 'дней до НГ')}
    </div>
  );
}
