/** Bridges to the Jarvis Mac app (Tauri). In a plain browser these do nothing. */
import type { Theme } from './useJarvis';

export const isNative = typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;

export async function setDesktopMode(on: boolean): Promise<boolean> {
  if (!isNative) return false;
  const { invoke } = await import('@tauri-apps/api/core');
  return invoke<boolean>('set_desktop_mode', { on });
}

export async function getDesktopMode(): Promise<boolean> {
  if (!isNative) return false;
  const { invoke } = await import('@tauri-apps/api/core');
  return invoke<boolean>('get_desktop_mode');
}

/** Open PREFERENCES.md in TextEdit (Mac app only). */
export async function editPreferences(): Promise<boolean> {
  if (!isNative) return false;
  const { invoke } = await import('@tauri-apps/api/core');
  await invoke('edit_preferences');
  return true;
}

/** Listen to an app event (menu bar, ⌥Space). Returns an unsubscribe function. */
export function onNative<T>(event: string, fn: (payload: T) => void): () => void {
  if (!isNative) return () => {};
  let off: (() => void) | null = null, dead = false;
  void import('@tauri-apps/api/event').then(({ listen }) => listen<T>(event, (e) => fn(e.payload))).then((u) => { if (dead) u(); else off = u; });
  return () => { dead = true; off?.(); };
}

export const DEFAULT_THEME: Theme = { base: 'blueprint', accent: '#d8fb3c', glass: 50, grid: true };

/** Paint a theme onto the page: base palette, accent, glass strength, grid. */
export function applyTheme(t: Theme) {
  const root = document.documentElement;
  root.dataset.theme = t.base;
  root.dataset.grid = t.grid ? 'on' : 'off';
  const hex = /^#[0-9a-f]{6}$/i.test(t.accent) ? t.accent : DEFAULT_THEME.accent;
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  root.style.setProperty('--accent', hex);
  root.style.setProperty('--accent-ink', lum > 0.55 ? '#141600' : '#ffffff');
  const k = Math.max(0, Math.min(100, t.glass));
  root.style.setProperty('--blur', `${Math.round(6 + k * 0.42)}px`);
  const frost = k > 50 ? ((k - 50) / 50) * (t.base === 'light' ? 0.35 : 0.09) : 0;
  root.style.setProperty('--frost', `rgba(255, 255, 255, ${frost.toFixed(3)})`);
  try { localStorage.setItem('jv-look', JSON.stringify(t)); } catch { /* ignore */ }
}

/** The last look used, for an instant first paint before Jarvis Core answers. */
export function cachedTheme(): Theme {
  try {
    const t = JSON.parse(localStorage.getItem('jv-look') ?? 'null');
    if (t && t.base) return { ...DEFAULT_THEME, ...t };
  } catch { /* ignore */ }
  return DEFAULT_THEME;
}
