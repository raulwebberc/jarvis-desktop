import type { SVGProps } from 'react';

type P = SVGProps<SVGSVGElement>;
const base = { viewBox: '0 0 24 24', fill: 'none', stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round', strokeLinejoin: 'round' } as const;

export const Icon = {
  home: (p: P) => <svg {...base} {...p}><path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" /></svg>,
  chat: (p: P) => <svg {...base} {...p}><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z" /></svg>,
  spark: (p: P) => <svg {...base} {...p}><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6" /></svg>,
  brain: (p: P) => <svg {...base} {...p}><circle cx="12" cy="12" r="3" /><circle cx="12" cy="12" r="8" /><path d="M12 4v5M12 15v5M4 12h5M15 12h5" /></svg>,
  link: (p: P) => <svg {...base} {...p}><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" /><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" /></svg>,
  clock: (p: P) => <svg {...base} {...p}><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></svg>,
  grid: (p: P) => <svg {...base} {...p}><rect x="4" y="4" width="6" height="6" rx="2" /><rect x="14" y="4" width="6" height="6" rx="2" /><rect x="4" y="14" width="6" height="6" rx="2" /><rect x="14" y="14" width="6" height="6" rx="2" /></svg>,
  gear: (p: P) => <svg {...base} {...p}><circle cx="12" cy="12" r="3" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1" /></svg>,
  plus: (p: P) => <svg {...base} strokeWidth={1.6} {...p}><path d="M12 5v14M5 12h14" /></svg>,
  x: (p: P) => <svg {...base} strokeWidth={1.6} {...p}><path d="M6 6l12 12M18 6L6 18" /></svg>,
  mic: (p: P) => <svg {...base} strokeWidth={1.6} {...p}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>,
  arrow: (p: P) => <svg {...base} strokeWidth={1.8} {...p}><path d="M7 17L17 7M8 7h9v9" /></svg>,
  stop: (p: P) => <svg viewBox="0 0 24 24" {...p}><rect x="5" y="5" width="14" height="14" rx="3" fill="currentColor" /></svg>,
  moon: (p: P) => <svg {...base} {...p}><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" /></svg>,
  sun: (p: P) => <svg {...base} {...p}><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></svg>,
  sound: (p: P) => <svg {...base} {...p}><path d="M4 9h4l5-4v14l-5-4H4z" /><path d="M16.5 8.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12" /></svg>,
  mute: (p: P) => <svg {...base} {...p}><path d="M4 9h4l5-4v14l-5-4H4z" /><path d="M17 9l5 6M22 9l-5 6" /></svg>,
  search: (p: P) => <svg {...base} strokeWidth={1.6} {...p}><circle cx="11" cy="11" r="6" /><path d="M20 20l-4.5-4.5" /></svg>,
  code: (p: P) => <svg {...base} strokeWidth={1.6} {...p}><path d="M9 8l-4 4 4 4M15 8l4 4-4 4" /></svg>,
  mail: (p: P) => <svg {...base} strokeWidth={1.6} {...p}><rect x="3" y="5" width="18" height="14" rx="3" /><path d="M4 7l8 6 8-6" /></svg>,
  trash: (p: P) => <svg {...base} {...p}><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" /></svg>,
  news: (p: P) => <svg {...base} {...p}><rect x="3" y="5" width="14" height="14" rx="2" /><path d="M17 9h3v8a2 2 0 0 1-2 2M7 9h6M7 13h6M7 16h4" /></svg>,
  note: (p: P) => <svg {...base} {...p}><path d="M5 4h10l4 4v12H5z" /><path d="M15 4v4h4M8 12h8M8 16h5" /></svg>,
  todo: (p: P) => <svg {...base} {...p}><rect x="4" y="4" width="16" height="16" rx="4" /><path d="M8.5 12l2.5 2.5 4.5-5" /></svg>,
  folder: (p: P) => <svg {...base} {...p}><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" /></svg>,
  tasks: (p: P) => <svg {...base} {...p}><path d="M9 6h11M9 12h11M9 18h11" /><path d="M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2" /></svg>,
  timer: (p: P) => <svg {...base} {...p}><circle cx="12" cy="13" r="8" /><path d="M12 9v4l2.5 1.5M10 2h4M12 2v3" /></svg>,
  cpu: (p: P) => <svg {...base} {...p}><rect x="6" y="6" width="12" height="12" rx="2" /><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4" /></svg>,
  pulse: (p: P) => <svg {...base} {...p}><path d="M3 12h4l2-6 4 12 2-6h6" /></svg>,
  undo: (p: P) => <svg {...base} {...p}><path d="M9 14L4 9l5-5" /><path d="M4 9h11a5 5 0 0 1 0 10h-3" /></svg>,
  redo: (p: P) => <svg {...base} {...p}><path d="M15 14l5-5-5-5" /><path d="M20 9H9a5 5 0 0 0 0 10h3" /></svg>,
  layers: (p: P) => <svg {...base} {...p}><path d="M12 3l9 5-9 5-9-5z" /><path d="M3 13l9 5 9-5" /></svg>,
  check: (p: P) => <svg {...base} strokeWidth={2.4} {...p}><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>,
  refresh: (p: P) => <svg {...base} {...p}><path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7" /></svg>,
  ear: (p: P) => <svg {...base} {...p}><path d="M6 9a6 6 0 1 1 12 0c0 3-2 4-3 5.5S14 18 12 19.5c-1.2.9-3 .4-3.5-1" /><path d="M9.5 9.5a2.5 2.5 0 0 1 5 0c0 1.5-1.5 2-1.5 3" /></svg>,
  earOff: (p: P) => <svg {...base} {...p}><path d="M6 9a6 6 0 0 1 10.4-4.1M18 9c0 3-2 4-3 5.5S14 18 12 19.5c-1.2.9-3 .4-3.5-1" /><path d="M3 3l18 18" /></svg>,
  voice: (p: P) => <svg {...base} {...p}><path d="M4 10v4M8 7v10M12 4v16M16 7v10M20 10v4" /></svg>,
  voiceOff: (p: P) => <svg {...base} {...p}><path d="M4 10v4M8 7v10M12 4v4M12 16v4M16 7v3M20 10v4" /><path d="M3 3l18 18" /></svg>,
  calendar: (p: P) => <svg {...base} {...p}><rect x="3.5" y="5" width="17" height="15" rx="3" /><path d="M3.5 10h17M8 3v4M16 3v4" /></svg>,
  agents: (p: P) => <svg {...base} {...p}><circle cx="12" cy="7" r="3" /><circle cx="5.5" cy="17" r="2.5" /><circle cx="18.5" cy="17" r="2.5" /><path d="M10.5 9.5L7 15M13.5 9.5L17 15" /></svg>,
  monitor: (p: P) => <svg {...base} {...p}><rect x="3" y="4" width="18" height="12" rx="2.5" /><path d="M9 20h6M12 16v4" /></svg>,
  tv: (p: P) => <svg {...base} {...p}><rect x="3" y="7" width="18" height="13" rx="3" /><path d="M8 3l4 4 4-4" /></svg>,
  cloud: (p: P) => <svg {...base} {...p}><path d="M7 18h10a4 4 0 0 0 .4-8A6 6 0 0 0 6 11a3.5 3.5 0 0 0 1 7z" /></svg>,
  chevL: (p: P) => <svg {...base} strokeWidth={1.7} {...p}><path d="M14.5 6l-6 6 6 6" /></svg>,
  chevR: (p: P) => <svg {...base} strokeWidth={1.7} {...p}><path d="M9.5 6l6 6-6 6" /></svg>,
  logo: (p: P) => (
    <svg width="26" height="26" viewBox="0 0 26 26" fill="none" {...p}>
      <circle cx="13" cy="13" r="12" stroke="currentColor" strokeWidth="1.2" opacity=".35" />
      <circle cx="13" cy="13" r="7.5" stroke="currentColor" strokeWidth="1.2" opacity=".7" />
      <circle cx="13" cy="13" r="3" fill="currentColor" />
    </svg>
  ),
};
