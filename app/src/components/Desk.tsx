import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { Icon } from './Icons';
import { sound } from '../lib/sound';
import type { Win } from '../lib/useJarvis';

export const WIN_ICON: Record<string, (p: any) => ReactNode> = {
  core: Icon.logo, system: Icon.cpu, activity: Icon.pulse, todo: Icon.todo, notes: Icon.note, news: Icon.news,
  projects: Icon.folder, tasks: Icon.tasks, timer: Icon.timer, clock: Icon.clock, tv: Icon.tv, agents: Icon.agents, calendar: Icon.calendar, pc: Icon.monitor, weather: Icon.cloud,
};

type Geo = { x: number; y: number; w: number; h: number };

/** The free-form desktop. Windows animate when Jarvis moves them and follow the pointer freely when you drag. */
export function Desk({
  windows, render, onMove, onFocus, onClose, onCoreCenter,
}: {
  windows: Win[];
  render: (w: Win) => ReactNode;
  onMove: (id: string, g: Geo) => void;
  onFocus: (id: string) => void;
  onClose: (id: string) => void;
  onCoreCenter: (p: { x: number; y: number } | null) => void;
}) {
  const desk = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<{ id: string; g: Geo } | null>(null);
  const [ghosts, setGhosts] = useState<Win[]>([]);
  // Keep a dropped window where you left it until Core confirms the new spot.
  const [pending, setPending] = useState<{ id: string; g: Geo } | null>(null);
  useEffect(() => setPending(null), [windows]);
  const prev = useRef<Win[] | null>(null);
  const localMove = useRef(0);

  // Sounds + exit animations when windows appear, disappear or get moved by Jarvis.
  useEffect(() => {
    const before = prev.current;
    prev.current = windows;
    if (!before) return;
    const ids = new Set(windows.map((w) => w.id));
    const gone = before.filter((w) => !ids.has(w.id));
    const added = windows.filter((w) => !before.some((b) => b.id === w.id));
    const moved = windows.some((w) => {
      const b = before.find((x) => x.id === w.id);
      return b && (Math.abs(b.x - w.x) + Math.abs(b.y - w.y) + Math.abs(b.w - w.w) + Math.abs(b.h - w.h)) > 0.01;
    });
    if (added.length) sound.play('winOpen');
    else if (gone.length) sound.play('winClose');
    else if (moved && performance.now() - localMove.current > 1200) sound.play('move');
    if (gone.length) {
      setGhosts((g) => [...g, ...gone]);
      setTimeout(() => setGhosts((g) => g.filter((x) => !gone.includes(x))), 300);
    }
  }, [windows]); // eslint-disable-line react-hooks/exhaustive-deps

  // Tell the background where the core window is (for the ripple effect).
  useLayoutEffect(() => {
    const core = windows.find((w) => w.type === 'core');
    const el = desk.current;
    if (!core || !el) return onCoreCenter(null);
    const r = el.getBoundingClientRect();
    onCoreCenter({ x: r.left + (core.x + core.w / 2) * r.width, y: r.top + (core.y + core.h * 0.42) * r.height });
  }, [windows, onCoreCenter]);

  const startDrag = (e: React.PointerEvent, w: Win, mode: 'move' | 'resize') => {
    if (e.button !== 0 || !desk.current) return;
    if ((e.target as HTMLElement).closest('button') && mode === 'move') return;
    e.preventDefault();
    const rect = desk.current.getBoundingClientRect();
    const sx = e.clientX, sy = e.clientY;
    const g0 = { x: w.x, y: w.y, w: w.w, h: w.h };
    let g = g0;
    onFocus(w.id);
    const move = (ev: PointerEvent) => {
      const dx = ev.clientX - sx, dy = ev.clientY - sy;
      if (mode === 'move') {
        const x = (g0.x * rect.width + dx) / rect.width;
        const y = (g0.y * rect.height + dy) / rect.height;
        g = { ...g0, x: Math.min(Math.max(x, 0), 1 - g0.w), y: Math.min(Math.max(y, 0), 1 - g0.h) };
      } else {
        const ww = (g0.w * rect.width + dx) / rect.width;
        const hh = (g0.h * rect.height + dy) / rect.height;
        g = { ...g0, w: Math.min(Math.max(ww, 180 / rect.width), 1 - g0.x), h: Math.min(Math.max(hh, 140 / rect.height), 1 - g0.y) };
      }
      setDrag({ id: w.id, g });
    };
    const up = () => {
      removeEventListener('pointermove', move);
      removeEventListener('pointerup', up);
      setDrag(null);
      if (g !== g0) {
        localMove.current = performance.now();
        setPending({ id: w.id, g });
        onMove(w.id, g);
      }
    };
    addEventListener('pointermove', move);
    addEventListener('pointerup', up);
  };

  const topZ = Math.max(0, ...windows.map((w) => w.z));
  const all = [...windows.map((w) => ({ w, closing: false })), ...ghosts.map((w) => ({ w, closing: true }))];

  return (
    <div className="desk" ref={desk}>
      {all.map(({ w, closing }) => {
        const g = drag?.id === w.id ? drag.g : pending?.id === w.id ? pending.g : w;
        const I = WIN_ICON[w.type] ?? Icon.grid;
        return (
          <section
            key={w.id + (closing ? '-x' : '')}
            className={`win glass${drag?.id === w.id ? ' dragging' : ''}${closing ? ' closing' : ''}${w.z === topZ ? ' top' : ''}`}
            style={{ left: `${g.x * 100}%`, top: `${g.y * 100}%`, width: `${g.w * 100}%`, height: `${g.h * 100}%`, zIndex: w.z }}
            onPointerDown={() => w.z !== topZ && onFocus(w.id)}
            aria-label={w.title}
          >
            <header className="win-head" onPointerDown={(e) => startDrag(e, w, 'move')}>
              <I className="ic" width={14} height={14} />
              <span className="win-title">{w.title}</span>
              <button className="x" aria-label={`Close ${w.title}`} onClick={() => onClose(w.id)}><Icon.x /></button>
            </header>
            <div className={`win-body${w.type === 'core' || w.type === 'timer' || w.type === 'clock' || w.type === 'tv' ? ' flush' : ''}`}>{render(w)}</div>
            <div className="win-resize" onPointerDown={(e) => startDrag(e, w, 'resize')} />
          </section>
        );
      })}
    </div>
  );
}
