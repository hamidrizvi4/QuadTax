'use client';

import { useEffect, useId, useRef, useState, type ReactNode } from 'react';

const BEZEL = 26; // px of curved edge that bends light
const STRENGTH = 44; // px a ray is displaced at the very edge

/** Displacement map of a rounded slab: neutral in the middle, pushing inward at the rim. */
function bezelMap(width: number, height: number, radius: number): string {
  const s = 0.5; // half resolution is enough for a smooth ramp
  const w = Math.max(1, Math.round(width * s));
  const h = Math.max(1, Math.round(height * s));
  const r = Math.min(radius * s, w / 2, h / 2);
  const bezel = Math.min(BEZEL * s, r);
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d')!;
  const image = ctx.createImageData(w, h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      // Vector from the rounded rectangle's inner skeleton to this pixel.
      const px = x + 0.5 - w / 2;
      const py = y + 0.5 - h / 2;
      const qx = Math.abs(px) - (w / 2 - r);
      const qy = Math.abs(py) - (h / 2 - r);
      let nx: number, ny: number, depth: number;
      if (qx > 0 && qy > 0) {
        const d = Math.hypot(qx, qy);
        depth = r - d;
        nx = (Math.sign(px) * qx) / d;
        ny = (Math.sign(py) * qy) / d;
      } else if (qx > qy) {
        depth = r - qx;
        nx = Math.sign(px);
        ny = 0;
      } else {
        depth = r - qy;
        nx = 0;
        ny = Math.sign(py);
      }
      const t = 1 - Math.min(1, Math.max(0, depth / bezel));
      const push = 1 - Math.sqrt(1 - t * t); // quarter-circle edge profile
      const i = (y * w + x) * 4;
      image.data[i] = 128 - nx * push * 127;
      image.data[i + 1] = 128 - ny * push * 127;
      image.data[i + 2] = 128;
      image.data[i + 3] = 255;
    }
  }
  ctx.putImageData(image, 0, 0);
  return canvas.toDataURL();
}

/** Only Chromium renders SVG filters behind an element; others claim support but skip it. */
function canRefract(): boolean {
  const brands = (navigator as { userAgentData?: { brands: { brand: string }[] } }).userAgentData
    ?.brands;
  return Boolean(brands?.some((b) => b.brand === 'Chromium'));
}

/** A slab of liquid glass. Bends what lies behind its edge; falls back to frosted glass. */
export function Glass({
  as: Tag = 'div',
  radius = 32,
  blur = 10,
  className = '',
  children,
}: {
  as?: 'div' | 'section' | 'header' | 'li' | 'article';
  radius?: number;
  blur?: number;
  className?: string;
  children: ReactNode;
}) {
  const id = `glass${useId().replace(/\W/g, '')}`;
  const lens = useRef<HTMLSpanElement>(null);
  const [map, setMap] = useState<{ url: string; w: number; h: number } | null>(null);

  useEffect(() => {
    const el = lens.current;
    if (!el || !canRefract()) return;
    let timer = 0;
    const observer = new ResizeObserver(() => {
      clearTimeout(timer);
      timer = window.setTimeout(() => {
        const { offsetWidth: w, offsetHeight: h } = el;
        // A tall page of glass is mostly body; its map would cost more than it shows.
        if (w && h && w * h < 1_200_000) setMap({ url: bezelMap(w, h, radius), w, h });
        else setMap(null);
      }, 80);
    });
    observer.observe(el);
    return () => {
      clearTimeout(timer);
      observer.disconnect();
    };
  }, [radius]);

  return (
    <Tag
      className={`glass ${className}`}
      style={{ '--glass-radius': `${radius}px`, '--glass-blur': `${blur}px` } as React.CSSProperties}
    >
      <span
        ref={lens}
        aria-hidden
        className="glass-lens"
        style={
          map
            ? { backdropFilter: `blur(${Math.min(blur, 3)}px) url(#${id}) saturate(1.5)` }
            : undefined
        }
      />
      {map && (
        <svg aria-hidden width="0" height="0" className="absolute">
          <filter
            id={id}
            x="0"
            y="0"
            width={map.w}
            height={map.h}
            filterUnits="userSpaceOnUse"
            colorInterpolationFilters="sRGB"
          >
            <feImage href={map.url} x="0" y="0" width={map.w} height={map.h} result="bezel" />
            <feDisplacementMap
              in="SourceGraphic"
              in2="bezel"
              scale={STRENGTH}
              xChannelSelector="R"
              yChannelSelector="G"
            />
          </filter>
        </svg>
      )}
      {children}
    </Tag>
  );
}
