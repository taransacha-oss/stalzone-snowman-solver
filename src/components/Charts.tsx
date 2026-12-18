import { useEffect, useRef, useState, type ReactNode } from 'react';
import { fmt } from './ui';

export const SERIES_COLORS = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)'];

function useWidth() {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(640);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(240, entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return { ref, width };
}

function Tip({ x, width, children }: { x: number; width: number; children: ReactNode }) {
  const right = x > width / 2;
  return (
    <div className="chart-tip" style={right ? { right: width - x + 12 } : { left: x + 12 }}>
      {children}
    </div>
  );
}

/** Rounds the axis up to a readable step with at most five intervals. */
function niceScale(min: number, max: number) {
  const rough = Math.max(1e-9, max - min) / 5;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = ([1, 2, 2.5, 5, 10].find((m) => m * power >= rough) ?? 10) * power;
  return { step, top: min + Math.ceil((max - min) / step - 1e-9) * step };
}

export interface LineSeries {
  name: string;
  color: string;
  points: Array<{ x: number; y: number }>;
}

interface LineChartProps {
  series: LineSeries[];
  height?: number;
  yMin?: number;
  yMax?: number;
  xTicks: number[];
  formatX: (x: number) => string;
  formatY: (y: number) => string;
  ariaLabel: string;
}

export function LineChart({ series, height = 240, yMin = 0, yMax, xTicks, formatX, formatY, ariaLabel }: LineChartProps) {
  const { ref, width } = useWidth();
  const [hoverX, setHoverX] = useState<number | null>(null);

  const all = series.flatMap((s) => s.points);
  if (all.length === 0) return <div ref={ref} className="chart" style={{ height }} />;

  const x0 = Math.min(...all.map((p) => p.x));
  const x1 = Math.max(...all.map((p) => p.x));
  const { step, top } = niceScale(yMin, yMax ?? Math.max(...all.map((p) => p.y)));
  const pad = { l: 46, r: 12, t: 10, b: 26 };
  const sx = (x: number) => pad.l + ((x - x0) / Math.max(1e-9, x1 - x0)) * (width - pad.l - pad.r);
  const sy = (y: number) => height - pad.b - ((y - yMin) / Math.max(1e-9, top - yMin)) * (height - pad.t - pad.b);
  const yTicks = Array.from({ length: Math.round((top - yMin) / step) + 1 }, (_, i) => yMin + i * step);
  const nearest = (s: LineSeries, x: number) =>
    s.points.reduce((a, b) => (Math.abs(b.x - x) < Math.abs(a.x - x) ? b : a));

  return (
    <div ref={ref} className="chart">
      <svg
        height={height}
        role="img"
        aria-label={ariaLabel}
        onPointerLeave={() => setHoverX(null)}
        onPointerMove={(e) => {
          const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
          const x = x0 + ((px - pad.l) / (width - pad.l - pad.r)) * (x1 - x0);
          setHoverX(nearest(series[0], Math.min(x1, Math.max(x0, x))).x);
        }}
      >
        {yTicks.map((y) => (
          <g key={y}>
            <line className="gridline" x1={pad.l} x2={width - pad.r} y1={sy(y)} y2={sy(y)} />
            <text x={pad.l - 8} y={sy(y) + 4} textAnchor="end">
              {formatY(y)}
            </text>
          </g>
        ))}
        {xTicks.map((x) => (
          <text
            key={x}
            x={sx(x)}
            y={height - 6}
            textAnchor={sx(x) > width - 40 ? 'end' : sx(x) < pad.l + 10 ? 'start' : 'middle'}
          >
            {formatX(x)}
          </text>
        ))}
        {hoverX !== null && (
          <line x1={sx(hoverX)} x2={sx(hoverX)} y1={pad.t} y2={height - pad.b} stroke="var(--border-hover)" />
        )}
        {series.map((s, i) => (
          <polyline
            key={i}
            fill="none"
            stroke={s.color}
            strokeWidth={2}
            strokeLinejoin="round"
            points={s.points.map((p) => `${sx(p.x).toFixed(1)},${sy(p.y).toFixed(1)}`).join(' ')}
          />
        ))}
        {hoverX !== null &&
          series.map((s, i) => {
            const p = nearest(s, hoverX);
            return (
              <circle key={i} cx={sx(p.x)} cy={sy(p.y)} r={4.5} fill={s.color} stroke="var(--surface)" strokeWidth={2} />
            );
          })}
      </svg>
      {hoverX !== null && (
        <Tip x={sx(hoverX)} width={width}>
          <div className="dim">{formatX(hoverX)}</div>
          {series.map((s, i) => (
            <div key={i} className="row nowrap" style={{ gap: 8 }}>
              <i style={{ width: 12, height: 3, borderRadius: 3, background: s.color }} />
              <b>{formatY(nearest(s, hoverX).y)}</b>
              <span className="muted">{s.name}</span>
            </div>
          ))}
        </Tip>
      )}
    </div>
  );
}

export function Legend({ series }: { series: Array<{ name: string; color: string }> }) {
  return (
    <div className="legend">
      {series.map((s, i) => (
        <span key={i}>
          <i style={{ background: s.color }} />
          {s.name}
        </span>
      ))}
    </div>
  );
}

interface BarChartProps {
  bars: Array<{ label: string; value: number; strong?: boolean }>;
  height?: number;
  tip: (bar: { label: string; value: number }) => string;
  ariaLabel: string;
}

export function BarChart({ bars, height = 200, tip, ariaLabel }: BarChartProps) {
  const { ref, width } = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...bars.map((b) => b.value));
  const slot = width / Math.max(1, bars.length);
  const barW = Math.min(34, slot - 4);
  const plot = height - 46;

  return (
    <div ref={ref} className="chart">
      <svg height={height} role="img" aria-label={ariaLabel}>
        {bars.map((b, i) => {
          const h = Math.max(3, (b.value / max) * plot);
          const x = i * slot + (slot - barW) / 2;
          const y = height - 24 - h;
          const r = Math.min(4, h);
          return (
            <g key={b.label} onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}>
              <rect className="bar-hit" x={i * slot} y={0} width={slot} height={height} fill="transparent" />
              <path
                d={`M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + barW - r} Q${x + barW},${y} ${x + barW},${y + r} V${y + h} Z`}
                fill={b.strong ? 'var(--series-1)' : 'var(--border-hover)'}
                opacity={hover === null || hover === i ? 1 : 0.6}
              />
              {slot >= 24 && (
                <text x={x + barW / 2} y={y - 6} textAnchor="middle">
                  {fmt(b.value)}
                </text>
              )}
              <text x={x + barW / 2} y={height - 6} textAnchor="middle">
                {b.label}
              </text>
            </g>
          );
        })}
      </svg>
      {hover !== null && bars[hover] && (
        <Tip x={hover * slot + slot / 2} width={width}>
          {tip(bars[hover])}
        </Tip>
      )}
    </div>
  );
}
