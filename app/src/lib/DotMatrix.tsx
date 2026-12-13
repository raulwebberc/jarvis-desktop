import { useEffect, useRef } from 'react';

const FONT: Record<string, string[]> = {
  '0': ['01110', '10001', '10011', '10101', '11001', '10001', '01110'],
  '1': ['00100', '01100', '00100', '00100', '00100', '00100', '01110'],
  '2': ['01110', '10001', '00001', '00010', '00100', '01000', '11111'],
  '3': ['11111', '00010', '00100', '00010', '00001', '10001', '01110'],
  '4': ['00010', '00110', '01010', '10010', '11111', '00010', '00010'],
  '5': ['11111', '10000', '11110', '00001', '00001', '10001', '01110'],
  '6': ['00110', '01000', '10000', '11110', '10001', '10001', '01110'],
  '7': ['11111', '00001', '00010', '00100', '01000', '01000', '01000'],
  '8': ['01110', '10001', '10001', '01110', '10001', '10001', '01110'],
  '9': ['01110', '10001', '10001', '01111', '00001', '00010', '01100'],
  ':': ['0', '0', '1', '0', '1', '0', '0'],
  '.': ['0', '0', '0', '0', '0', '0', '1'],
  ',': ['00', '00', '00', '00', '00', '01', '10'],
  '%': ['11001', '11010', '00010', '00100', '01000', '01011', '10011'],
  '-': ['000', '000', '000', '111', '000', '000', '000'],
  ' ': ['00', '00', '00', '00', '00', '00', '00'],
};
const NS = 'http://www.w3.org/2000/svg';
const reduce = typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches;

type El = HTMLSpanElement & { _sig?: string };

/** Paints `text` as a 5x7 dot-matrix SVG. Changed dots fade with a random stagger. */
function paint(el: El, text: string, dot: number, gap: number, instant: boolean) {
  const step = dot + gap;
  const glyphs = [...text].map((c) => FONT[c] ?? FONT[' ']);
  const sig = `${dot}/${gap}/` + glyphs.map((g) => g[0].length).join('-');
  const bits: boolean[] = [];
  glyphs.forEach((g) => {
    for (let y = 0; y < 7; y++) for (let x = 0; x < g[0].length; x++) bits.push(g[y][x] === '1');
  });
  if (el._sig !== sig) {
    let cols = 0;
    const pos: [number, number][] = [];
    glyphs.forEach((g) => {
      const w = g[0].length;
      for (let y = 0; y < 7; y++) for (let x = 0; x < w; x++) pos.push([cols + x, y]);
      cols += w + 1;
    });
    cols -= 1;
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('width', String(Math.max(0, cols * step - gap)));
    svg.setAttribute('height', String(7 * step - gap));
    svg.setAttribute('aria-hidden', 'true');
    pos.forEach(([x, y], i) => {
      const c = document.createElementNS(NS, 'circle');
      c.setAttribute('cx', String(x * step + dot / 2));
      c.setAttribute('cy', String(y * step + dot / 2));
      c.setAttribute('r', String(dot / 2));
      if (bits[i]) c.classList.add('on');
      svg.appendChild(c);
    });
    el.replaceChildren(svg);
    el._sig = sig;
    return;
  }
  el.querySelectorAll('circle').forEach((c, i) => {
    if (c.classList.contains('on') === bits[i]) return;
    c.style.transitionDelay = instant || reduce ? '0ms' : `${(Math.random() * 220) | 0}ms`;
    c.classList.toggle('on', bits[i]);
  });
}

export function DotMatrix({
  value,
  dot = 4,
  gap = 2,
  countUp = false,
  label,
}: {
  value: string;
  dot?: number;
  gap?: number;
  /** Animate numbers counting up from zero on first render. */
  countUp?: boolean;
  label?: string;
}) {
  const ref = useRef<El>(null);
  const first = useRef(true);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const target = parseInt(value.replace(/,/g, ''), 10);
    if (first.current && countUp && !reduce && Number.isFinite(target)) {
      first.current = false;
      const fmt = (n: number) => (value.includes(',') ? n.toLocaleString('en-US') : String(n)).padStart(value.length, ' ');
      const t0 = performance.now();
      let raf = 0;
      const tick = (now: number) => {
        const p = Math.min(1, (now - t0) / 1100);
        const e = 1 - Math.pow(1 - p, 3);
        paint(el, p < 1 ? fmt(Math.round(target * e)) : value, dot, gap, p < 1);
        if (p < 1) raf = requestAnimationFrame(tick);
      };
      raf = requestAnimationFrame(tick);
      return () => cancelAnimationFrame(raf);
    }
    first.current = false;
    paint(el, value, dot, gap, false);
  }, [value, dot, gap, countUp]);

  return <span className="dm" ref={ref} role="img" aria-label={label ?? value} />;
}
