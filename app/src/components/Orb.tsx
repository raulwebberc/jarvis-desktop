import { useEffect, useRef } from 'react';
import type { CoreState } from '../lib/useJarvis';

/** Per-state energy (size of motion) and speed. */
const LOOK: Record<CoreState, { e: number; s: number }> = {
  offline: { e: 0.02, s: 0.12 },
  idle: { e: 0.14, s: 0.35 },
  listening: { e: 0.6, s: 0.8 },
  thinking: { e: 0.45, s: 2.6 },
  speaking: { e: 0.9, s: 1.1 },
};

/** The animated core: glass sphere, waveform ring, orbiting arcs and a tick dial. */
export function Orb({ state, theme, level }: { state: CoreState; theme: string; level?: { current: number } }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const live = useRef({ state, theme, level });
  live.current = { state, theme, level };

  useEffect(() => {
    const cv = canvas.current!;
    const ctx = cv.getContext('2d')!;
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
    let W = 0, H = 0, dpr = 1, raf = 0, last = performance.now();
    const orb = { e: 0.14, s: 0.35, phase: 0, lv: 0 };

    const ro = new ResizeObserver(() => {
      dpr = Math.min(devicePixelRatio || 1, 2);
      W = cv.clientWidth; H = cv.clientHeight;
      cv.width = W * dpr; cv.height = H * dpr;
    });
    ro.observe(cv);

    let accent = '#d8fb3c', accentAt = -1e9;
    const draw = (now: number) => {
      raf = requestAnimationFrame(draw);
      if (now - accentAt > 800) { // follows the theme editor's accent colour
        accentAt = now;
        accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim() || accent;
      }
      if (document.hidden || !W) return;
      const dt = Math.min(0.05, (now - last) / 1000); last = now;
      const { state: st, theme: th, level: lvRef } = live.current;
      const L = LOOK[st];
      // React to real audio: your voice while listening, Jarvis's voice while speaking.
      const target = (st === 'listening' || st === 'speaking') && lvRef ? lvRef.current : 0;
      orb.lv += (target - orb.lv) * (target > orb.lv ? 0.45 : 0.12);
      orb.e += (L.e - orb.e) * 0.06;
      orb.s += (L.s - orb.s) * 0.05;
      orb.phase += dt * orb.s * (reduce ? 0.15 : 1);
      const audio = st === 'listening' || (st === 'speaking' && orb.lv > 0.03);
      const e = orb.e * (audio ? 0.45 + orb.lv * 1.8 : 1), p = orb.phase, dark = th !== 'light';
      const ink = th === 'blueprint' ? '226,236,252' : dark ? '238,239,241' : '17,18,21';
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, H);
      const cx = W / 2, cy = H / 2, R = Math.min(W, H) / 2 / 2.6;

      // soft iridescent glow
      ctx.globalCompositeOperation = dark ? 'lighter' : 'source-over';
      const hues = st === 'offline' ? [[120, 120, 128], [100, 100, 110], [140, 140, 150]] : [[160, 196, 232], [204, 192, 238], [218, 240, 180]];
      hues.forEach((c, i) => {
        const a = p * 0.45 + i * 2.1;
        const ox = Math.cos(a) * R * 0.38 * (1 + e), oy = Math.sin(a * 1.3) * R * 0.3 * (1 + e);
        const rr = R * (1.7 + e * 0.6);
        const g = ctx.createRadialGradient(cx + ox, cy + oy, 0, cx + ox, cy + oy, rr);
        g.addColorStop(0, `rgba(${c},${dark ? 0.2 : 0.55})`);
        g.addColorStop(1, `rgba(${c},0)`);
        ctx.fillStyle = g;
        ctx.beginPath(); ctx.arc(cx + ox, cy + oy, rr, 0, 7); ctx.fill();
      });

      // glass core
      ctx.globalCompositeOperation = 'source-over';
      const cr = R * (1 + Math.sin(p * 3) * 0.025 * (1 + e * 3) + orb.lv * 0.09);
      const g = ctx.createRadialGradient(cx - cr * 0.3, cy - cr * 0.35, cr * 0.05, cx, cy, cr);
      g.addColorStop(0, dark ? 'rgba(255,255,255,.32)' : 'rgba(255,255,255,1)');
      g.addColorStop(0.6, dark ? 'rgba(255,255,255,.08)' : 'rgba(255,255,255,.55)');
      g.addColorStop(1, dark ? 'rgba(255,255,255,.02)' : 'rgba(255,255,255,.15)');
      ctx.fillStyle = g;
      ctx.beginPath(); ctx.arc(cx, cy, cr, 0, 7); ctx.fill();
      ctx.strokeStyle = `rgba(255,255,255,${dark ? 0.18 : 0.9})`; ctx.lineWidth = 1; ctx.stroke();

      // waveform ring
      ctx.beginPath();
      const N = 220, amp = st === 'speaking' ? 1 : st === 'listening' ? 0.7 : 0.25;
      for (let i = 0; i <= N; i++) {
        const a = (i / N) * Math.PI * 2;
        const r = R * 1.12 + R * e * amp * (Math.sin(a * 6 + p * 3) * 0.07 + Math.sin(a * 11 - p * 5) * 0.045 + Math.sin(a * 3 + p * 7) * 0.05);
        const x = cx + Math.cos(a) * r, y = cy + Math.sin(a) * r;
        if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      }
      ctx.strokeStyle = `rgba(${ink},.55)`; ctx.lineWidth = 1; ctx.stroke();

      // concentric rings + rotating arcs
      for (let i = 0; i < 3; i++) {
        const r = R * (1.42 + i * 0.3) + Math.sin(p * 1.4 - i) * R * 0.03 * (1 + e * 2);
        ctx.beginPath(); ctx.arc(cx, cy, r, 0, 7);
        ctx.strokeStyle = `rgba(${ink},${0.13 - i * 0.03})`; ctx.lineWidth = 0.75; ctx.stroke();
        const rot = p * (i % 2 ? -0.55 : 0.8) * (1 + i * 0.35) + i * 2;
        const len = (0.18 + 0.4 * e) * (1 - i * 0.18) * Math.PI;
        ctx.beginPath(); ctx.arc(cx, cy, r, rot, rot + len);
        ctx.strokeStyle = `rgba(${ink},${0.75 - i * 0.18})`; ctx.lineWidth = 1.5; ctx.lineCap = 'round'; ctx.stroke();
        if (i === 1 && st !== 'offline') {
          ctx.beginPath(); ctx.arc(cx + Math.cos(rot + len) * r, cy + Math.sin(rot + len) * r, 3.2, 0, 7);
          ctx.fillStyle = accent; ctx.fill();
        }
      }

      // tick dial with a sweeping highlight while thinking
      const TR = R * 2.32, T = 120, sweep = (p * 0.6) % (Math.PI * 2);
      for (let i = 0; i < T; i++) {
        const a = (i / T) * Math.PI * 2 + p * 0.04;
        const d = Math.abs((((a - sweep) % (Math.PI * 2)) + Math.PI * 3) % (Math.PI * 2) - Math.PI);
        const hot = st === 'thinking' ? Math.max(0, 1 - d / 0.7) : 0;
        const len = (i % 10 === 0 ? 8 : 3.5) + hot * 6;
        ctx.beginPath();
        ctx.moveTo(cx + Math.cos(a) * TR, cy + Math.sin(a) * TR);
        ctx.lineTo(cx + Math.cos(a) * (TR + len), cy + Math.sin(a) * (TR + len));
        ctx.strokeStyle = `rgba(${ink},${0.18 + hot * 0.6})`; ctx.lineWidth = 1; ctx.stroke();
      }
    };
    raf = requestAnimationFrame(draw);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); };
  }, []);

  return <canvas ref={canvas} aria-hidden="true" />;
}
