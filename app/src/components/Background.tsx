import { useEffect, useRef } from 'react';
import type { CoreState } from '../lib/useJarvis';

/** Blueprint grid with a cursor spotlight, edge rulers and ripples from the core. */
export function Background({ origin, state }: { origin: { x: number; y: number } | null; state: CoreState }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let raf = 0, mx = -999, my = -999;
    const move = (e: PointerEvent) => {
      mx = e.clientX; my = e.clientY;
      if (!raf) raf = requestAnimationFrame(() => {
        raf = 0;
        ref.current?.style.setProperty('--mx', `${mx}px`);
        ref.current?.style.setProperty('--my', `${my}px`);
      });
    };
    addEventListener('pointermove', move);
    return () => { removeEventListener('pointermove', move); cancelAnimationFrame(raf); };
  }, []);

  const active = state === 'speaking' || state === 'thinking' || state === 'listening';
  const ticksX = Array.from({ length: 21 }, (_, i) => i * 5);
  const ticksY = Array.from({ length: 11 }, (_, i) => i * 10);

  return (
    <div className="bp" ref={ref} aria-hidden="true">
      <div className="bp-blobs"><i /><i /><i /></div>
      <div className="bp-grid" />
      <div className="bp-glow" />
      <div className="bp-vignette" />
      <div className="bp-ruler top mono">{ticksX.map((t) => <span key={t} style={{ left: `${t}%` }}>{t % 10 === 0 ? String(t).padStart(3, '0') : '·'}</span>)}</div>
      <div className="bp-ruler left mono">{ticksY.map((t) => <span key={t} style={{ top: `${t}%` }}>{String(t).padStart(3, '0')}</span>)}</div>
      {origin && (
        <>
          <div className="bp-cross" style={{ left: origin.x, top: origin.y }} />
          {[0, 1, 2].map((i) => <div key={i} className={`bp-ripple${active ? ' on' : ''}`} style={{ left: origin.x, top: origin.y, animationDelay: `${i * 0.8}s` }} />)}
        </>
      )}
    </div>
  );
}
