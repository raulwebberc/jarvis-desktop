import { useEffect, useRef, useState } from 'react';
import { Icon } from './Icons';
import { sound } from '../lib/sound';
import { applyTheme, editPreferences, isNative } from '../lib/native';
import type { Theme, UiPrefs } from '../lib/useJarvis';

const BASES: [Theme['base'], string][] = [['blueprint', 'Blueprint'], ['graphite', 'Graphite'], ['light', 'Light']];
const ACCENTS: [string, string][] = [
  ['#d8fb3c', 'Lime'], ['#5ee7ff', 'Cyan'], ['#6aa8ff', 'Blue'], ['#b69cff', 'Violet'], ['#ff8ad8', 'Pink'],
  ['#ff7a6b', 'Coral'], ['#ffb547', 'Amber'], ['#6dffb0', 'Mint'], ['#f2f4f8', 'White'],
];

/** Appearance editor: base theme, accent, glass strength, grid, saved themes, desktop mode. */
export function ThemePanel({ ui, uiCmd, desktop, onDesktop, onClose, pause, onPause }: {
  ui: UiPrefs; uiCmd: (action: string, extra?: Record<string, unknown>) => void;
  pause: number; onPause: (seconds: number) => void;
  desktop: boolean; onDesktop: (on: boolean) => void; onClose: () => void;
}) {
  const t = ui.theme;
  const [name, setName] = useState('');
  const [glass, setGlass] = useState(t.glass);
  const [p, setP] = useState(pause);
  useEffect(() => setP(pause), [pause]);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => setGlass(t.glass), [t.glass]);

  useEffect(() => {
    const close = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node) && !(e.target as HTMLElement).closest('[data-theme-btn]')) onClose();
    };
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    addEventListener('pointerdown', close);
    addEventListener('keydown', esc);
    return () => { removeEventListener('pointerdown', close); removeEventListener('keydown', esc); };
  }, [onClose]);

  const set = (patch: Partial<Theme>) => {
    applyTheme({ ...t, ...patch }); // instant, before Core confirms
    uiCmd('set', { theme: patch });
    sound.play('toggle');
  };
  const saved = Object.entries(ui.themes);

  return (
    <div className="popover theme-panel glass" ref={ref} role="dialog" aria-label="Appearance">
      <h5>Appearance</h5>

      <div className="tp-label">Base</div>
      <div className="tp-seg">
        {BASES.map(([b, label]) => (
          <button key={b} className={t.base === b ? 'on' : ''} onClick={() => set({ base: b })}>{label}</button>
        ))}
      </div>

      <div className="tp-label">Accent</div>
      <div className="tp-swatches">
        {ACCENTS.map(([c, label]) => (
          <button key={c} className={`tp-sw${t.accent.toLowerCase() === c ? ' on' : ''}`} style={{ background: c }} onClick={() => set({ accent: c })} aria-label={label} title={label} />
        ))}
        <label className="tp-sw tp-custom" title="Custom colour">
          <input type="color" value={t.accent} onChange={(e) => applyTheme({ ...t, accent: e.target.value })} onBlur={(e) => set({ accent: e.target.value })} aria-label="Custom accent colour" />
          <Icon.plus />
        </label>
      </div>

      <div className="tp-label">Glass <span className="mono">{glass < 30 ? 'clear' : glass > 70 ? 'frosted' : 'balanced'}</span></div>
      <input className="tp-range" type="range" min={0} max={100} value={glass} aria-label="Glass strength"
        onChange={(e) => { const g = +e.target.value; setGlass(g); applyTheme({ ...t, glass: g }); }}
        onPointerUp={() => set({ glass })} onKeyUp={() => set({ glass })} />

      <button className="tp-toggle" onClick={() => set({ grid: !t.grid })} aria-pressed={t.grid}>
        <span>Background grid</span><i className={t.grid ? 'on' : ''} />
      </button>
      <button className="tp-toggle" onClick={() => onDesktop(!desktop)} aria-pressed={desktop} disabled={!isNative}
        title={isNative ? 'Jarvis fills the screen behind your other windows' : 'Only in the Jarvis Mac app'}>
        <span>Desktop mode{!isNative && <em> · Mac app only</em>}</span><i className={desktop ? 'on' : ''} />
      </button>

      <BrainPicker ui={ui} uiCmd={uiCmd} />

      <h5 style={{ marginTop: 10 }}>Voice</h5>
      <VoicePicker ui={ui} uiCmd={uiCmd} />
      <div className="tp-label">Pause before I stop listening <span className="mono">{p.toFixed(1)} s</span></div>
      <input className="tp-range" type="range" min={0.6} max={4} step={0.1} value={p} aria-label="Pause before Jarvis stops listening"
        onChange={(e) => setP(+e.target.value)} onPointerUp={() => onPause(p)} onKeyUp={() => onPause(p)} />

      <button className="tp-toggle" onClick={() => { void editPreferences(); sound.play('click'); onClose(); }} disabled={!isNative}
        title={isNative ? 'Opens PREFERENCES.md in TextEdit (⌘,)' : 'Edit ~/JARVIS/PREFERENCES.md in any text editor'}>
        <span>Edit preferences…{!isNative && <em> · Mac app only</em>}</span><span className="mono" style={{ color: 'var(--muted)', fontSize: 11 }}>⌘,</span>
      </button>

      <div className="tp-label">Saved themes</div>
      {saved.length > 0 && (
        <div className="tp-saved">
          {saved.map(([n, th]) => (
            <span className="tp-chip" key={n}>
              <button onClick={() => { applyTheme(th); uiCmd('load', { name: n }); sound.play('click'); }}>
                <i style={{ background: th.accent }} />{n}
              </button>
              <button className="x" onClick={() => uiCmd('delete', { name: n })} aria-label={`Delete theme ${n}`}><Icon.x /></button>
            </span>
          ))}
        </div>
      )}
      <form className="add-row" onSubmit={(e) => { e.preventDefault(); if (name.trim()) { uiCmd('save', { name: name.trim() }); setName(''); sound.play('check'); } }}>
        <Icon.plus />
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Save this look as…" aria-label="Theme name" />
      </form>
      <button className="tp-reset" onClick={() => uiCmd('reset')}>Reset to default</button>
    </div>
  );
}

/** How Jarvis sounds: the local voice (Kokoro) or ElevenLabs (needs ELEVENLABS_API_KEY in ~/JARVIS/.env). */
function VoicePicker({ ui, uiCmd }: { ui: UiPrefs; uiCmd: (action: string, extra?: Record<string, unknown>) => void }) {
  const t = ui.tts ?? { engine: 'local', voice: '' };
  const voices = ui.eleven_voices ?? [];
  const hasKey = !!ui.keys?.elevenlabs;
  const known = voices.some(([id]) => id === t.voice);
  const [custom, setCustom] = useState(known ? '' : t.voice);
  const [customOpen, setCustomOpen] = useState(!known);
  const pick = (engine: string, voice = t.voice) => { uiCmd('tts', { engine, voice }); sound.play('toggle'); };
  return (
    <>
      <div className="tp-seg">
        <button className={t.engine === 'local' ? 'on' : ''} onClick={() => pick('local')}>Local</button>
        <button className={t.engine === 'elevenlabs' ? 'on' : ''} onClick={() => pick('elevenlabs')} disabled={!hasKey}
          title={hasKey ? undefined : 'Add ELEVENLABS_API_KEY to ~/JARVIS/.env'}>ElevenLabs</button>
      </div>
      {t.engine === 'elevenlabs' && (
        <>
          <select className="tp-select" value={customOpen ? 'custom' : t.voice} aria-label="ElevenLabs voice"
            onChange={(e) => { const v = e.target.value; setCustomOpen(v === 'custom'); if (v !== 'custom') pick('elevenlabs', v); }}>
            {voices.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            <option value="custom">Your own voice ID…</option>
          </select>
          {customOpen && (
            <form className="add-row" onSubmit={(e) => { e.preventDefault(); if (custom.trim()) pick('elevenlabs', custom.trim()); }}>
              <input value={custom} onChange={(e) => setCustom(e.target.value)} placeholder="Paste a voice ID, press Enter" aria-label="ElevenLabs voice ID" />
            </form>
          )}
        </>
      )}
      <button className="tp-reset" onClick={() => uiCmd('tts_test')}>Play a test sentence</button>
      <div className="tp-note">
        {t.engine === 'local' ? 'Kokoro, on this Mac: free and private.'
          : 'More natural. Each spoken reply uses ElevenLabs credits; if it fails, Jarvis uses the local voice.'}
      </div>
    </>
  );
}

/** Which AI runs Jarvis: the local model, Claude or OpenAI (needs an API key in ~/JARVIS/.env). */
function BrainPicker({ ui, uiCmd }: { ui: UiPrefs; uiCmd: (action: string, extra?: Record<string, unknown>) => void }) {
  const b = ui.brain ?? { provider: 'local', model: '', effort: 'low' };
  const keys = ui.keys ?? { anthropic: false, openai: false };
  useEffect(() => { if (b.provider === 'openai' || keys.openai) uiCmd('brain_models'); }, [keys.openai]); // eslint-disable-line react-hooks/exhaustive-deps
  const pick = (provider: string, model = '') => { uiCmd('brain', { provider, model }); sound.play('toggle'); };
  const missing = b.provider === 'claude' ? !keys.anthropic : b.provider === 'openai' ? !keys.openai : false;
  return (
    <>
      <h5 style={{ marginTop: 10 }}>Brain</h5>
      <div className="tp-seg">
        {([['local', 'Local'], ['claude', 'Claude'], ['openai', 'OpenAI']] as const).map(([p, label]) => (
          <button key={p} className={b.provider === p ? 'on' : ''} onClick={() => pick(p)}
            disabled={(p === 'claude' && !keys.anthropic) || (p === 'openai' && !keys.openai)}
            title={(p === 'claude' && !keys.anthropic) ? 'Add ANTHROPIC_API_KEY to ~/JARVIS/.env' : (p === 'openai' && !keys.openai) ? 'Add OPENAI_API_KEY to ~/JARVIS/.env' : undefined}>
            {label}
          </button>
        ))}
      </div>
      {b.provider === 'claude' && (
        <select className="tp-select" value={b.model} onChange={(e) => pick('claude', e.target.value)} aria-label="Claude model">
          {(ui.claude_models ?? []).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      )}
      {b.provider === 'openai' && (
        <select className="tp-select" value={b.model} onChange={(e) => pick('openai', e.target.value)} aria-label="OpenAI model">
          {!b.model && <option value="">Choose a model…</option>}
          {(ui.openai_models ?? (b.model ? [b.model] : [])).map((id) => <option key={id} value={id}>{id}</option>)}
        </select>
      )}
      <div className="tp-note">
        {missing ? 'No API key found in ~/JARVIS/.env.'
          : b.provider === 'local' ? 'Runs on this Mac: private and free.'
          : b.provider === 'openai' && !b.model ? (ui.openai_error ?? 'Pick a model to start using OpenAI.')
          : 'Cloud: smarter, but your messages, to-dos and calendar go to the provider, and each reply costs a little.'}
      </div>
    </>
  );
}
