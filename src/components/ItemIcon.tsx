import { useEffect, useState } from 'react';
import { Backpack, Box, Crosshair, Gem, Package, Shield, Wrench, type LucideIcon } from 'lucide-react';

const CACHE_BASE = 'http://szcache.localhost';
const REMOTE_BASE = 'https://raw.githubusercontent.com/EXBO-Studio/stalzone-database/main';

const FALLBACKS: Array<[string, LucideIcon]> = [
  ['weapon', Crosshair],
  ['armor', Shield],
  ['artefact', Gem],
  ['containers', Box],
  ['backpacks', Backpack],
  ['attachment', Wrench],
];

interface ItemIconProps {
  src?: string;
  category?: string;
  rank?: string;
  size?: number;
}

export function ItemIcon({ src = '', category = '', rank = '', size = 56 }: ItemIconProps) {
  // The local cache may be unable to fetch, so GitHub is tried before the drawn placeholder.
  const sources = src.startsWith(CACHE_BASE) ? [src, src.replace(CACHE_BASE, REMOTE_BASE)] : src ? [src] : [];
  const [attempt, setAttempt] = useState(0);
  useEffect(() => setAttempt(0), [src]);

  const Fallback = FALLBACKS.find(([prefix]) => category.startsWith(prefix))?.[1] ?? Package;

  return (
    <span className={`item-icon ${rank ? `rank-${rank}` : ''}`} style={{ width: size, height: size }}>
      {sources[attempt] ? (
        <img src={sources[attempt]} alt="" loading="lazy" draggable={false} onError={() => setAttempt((a) => a + 1)} />
      ) : (
        <Fallback size={Math.round(size * 0.44)} strokeWidth={1.5} />
      )}
    </span>
  );
}
