import { useState } from 'react';
import { Box, Crosshair, Disc, Package, Shield, Wrench } from 'lucide-react';

interface ItemIconProps {
  src?: string;
  category?: string;
  size?: number;
}

export function ItemIcon({ src, category = '', size = 34 }: ItemIconProps) {
  const [failed, setFailed] = useState(false);

  const renderFallback = () => {
    const iconSize = Math.max(14, Math.round(size * 0.52));
    if (category.startsWith('weapon')) return <Crosshair size={iconSize} strokeWidth={1.6} />;
    if (category.startsWith('armor')) return <Shield size={iconSize} strokeWidth={1.6} />;
    if (category.startsWith('artefact')) return <Disc size={iconSize} strokeWidth={1.6} />;
    if (category.startsWith('containers')) return <Box size={iconSize} strokeWidth={1.6} />;
    if (category.startsWith('attachment')) return <Wrench size={iconSize} strokeWidth={1.6} />;
    return <Package size={iconSize} strokeWidth={1.6} />;
  };

  return (
    <div
      style={{
        width: size,
        height: size,
        minWidth: size,
        background: 'var(--bg)',
        border: '1px solid var(--border)',
        borderRadius: 'var(--radius)',
        display: 'grid',
        placeItems: 'center',
        color: 'var(--text-muted)',
        overflow: 'hidden',
      }}
    >
      {src && !failed ? (
        <img
          src={src}
          alt=""
          loading="lazy"
          onError={() => setFailed(true)}
          style={{ width: '84%', height: '84%', objectFit: 'contain' }}
        />
      ) : (
        renderFallback()
      )}
    </div>
  );
}
