import { useEffect, useRef } from 'react';
import type { SnowfallIntensity } from '../types/ipc';

interface SnowfallCanvasProps {
  enabled: boolean;
  intensity: SnowfallIntensity;
}

interface Flake {
  x: number;
  y: number;
  r: number;
  vy: number;
  vx: number;
  alpha: number;
  layer: 0 | 1;
  phase: number;
}

const PRESETS: Record<SnowfallIntensity, { count: number; speed: number; alpha: number }> = {
  light: { count: 34, speed: 0.45, alpha: 0.24 },
  medium: { count: 64, speed: 0.72, alpha: 0.34 },
  blizzard: { count: 112, speed: 1.15, alpha: 0.42 },
};

export function SnowfallCanvas({ enabled, intensity }: SnowfallCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (!enabled) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const preset = PRESETS[intensity] ?? PRESETS.light;
    let width = window.innerWidth;
    let height = window.innerHeight;
    let rafId = 0;
    let paused = document.hidden;

    const resize = () => {
      width = window.innerWidth;
      height = window.innerHeight;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();

    const makeFlake = (randomY: boolean): Flake => {
      const layer: 0 | 1 = Math.random() < 0.62 ? 0 : 1;
      return {
        x: Math.random() * width,
        y: randomY ? Math.random() * height : -8,
        r: layer === 0 ? 0.9 + Math.random() * 0.9 : 1.5 + Math.random() * 1.1,
        vy: (layer === 0 ? 0.38 : 0.78) * preset.speed * (0.75 + Math.random() * 0.5),
        vx: (layer === 0 ? 0.14 : 0.32) * (Math.random() - 0.35),
        alpha: (layer === 0 ? 0.55 : 1.0) * preset.alpha,
        layer,
        phase: Math.random() * Math.PI * 2,
      };
    };

    const flakes: Flake[] = Array.from({ length: preset.count }, () => makeFlake(true));

    let lastTs = performance.now();
    const tick = (now: number) => {
      if (paused) return;
      const dt = Math.min(48, now - lastTs) / 16.667;
      lastTs = now;

      ctx.clearRect(0, 0, width, height);
      for (let i = 0; i < flakes.length; i++) {
        const f = flakes[i];
        f.phase += 0.014 * dt;
        f.y += f.vy * dt;
        f.x += (f.vx + Math.sin(f.phase) * (f.layer === 0 ? 0.16 : 0.28)) * dt;

        if (f.y > height + 6) {
          flakes[i] = makeFlake(false);
          continue;
        }
        if (f.x < -8) f.x = width + 6;
        if (f.x > width + 8) f.x = -6;

        ctx.fillStyle = `rgba(214, 228, 245, ${f.alpha.toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(f.x, f.y, f.r, 0, Math.PI * 2);
        ctx.fill();
      }
      rafId = requestAnimationFrame(tick);
    };

    const onVisibility = () => {
      paused = document.hidden;
      if (paused) {
        if (rafId) cancelAnimationFrame(rafId);
        rafId = 0;
      } else {
        lastTs = performance.now();
        if (!rafId) rafId = requestAnimationFrame(tick);
      }
    };

    window.addEventListener('resize', resize);
    document.addEventListener('visibilitychange', onVisibility);
    if (!paused) {
      rafId = requestAnimationFrame(tick);
    }

    return () => {
      if (rafId) cancelAnimationFrame(rafId);
      window.removeEventListener('resize', resize);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [enabled, intensity]);

  if (!enabled) return null;

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      style={{
        position: 'fixed',
        inset: 0,
        pointerEvents: 'none',
        zIndex: 50,
      }}
    />
  );
}
