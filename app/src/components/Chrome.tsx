import { useEffect, useRef, useState } from 'react';
import { Icon } from './Icons';
import { WIN_ICON } from './Desk';
import { DotMatrix } from '../lib/DotMatrix';
import { sound } from '../lib/sound';
import type { CoreState, Jarvis, Stats, VoiceStatus, Workspace } from '../lib/useJarvis';

const pad2 = (n: number) => String(n).padStart(2, '0');

/* ───────── Top bar ───────── */
const SPEAK_LABEL = { voice: 'Speaks replies to voice requests', always: 'Speaks every reply', never: 'Never speaks' } as const;

export function TopBar({
  state, connected, stats, theme, onTheme, muted, onMute, voice, onWake, onSpeak,
}: {
  state: CoreState; connected: boolean; stats: Stats | null; theme: string; onTheme: () => void; muted: boolean; onMute: () => void;
  voice: VoiceStatus | null; onWake: () => void; onSpeak: () => void;
}) {
  const [now, setNow] = useState(new Date());
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(t); }, []);
  const h = now.getHours();
  const greeting = h < 5 ? 'Still up?' : h < 12 ? 'Good morning.' : h < 18 ? 'Good afternoon.' : 'Good evening.';
  const sub = !connected ? 'Jarvis Core offline · reconnecting' : state === 'idle' ? 'All systems nominal' : state === 'thinking' ? 'Thinking…' : state === 'speaking' ? 'Responding…' : 'Listening…';
  return (
    <header className="topbar" data-tauri-drag-region>
      <div className="brand" data-tauri-drag-region><Icon.logo />jarvis</div>
      <div className="greet" data-tauri-drag-region><b>{greeting}</b><span>{now.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' })} · {sub}</span></div>
      <div className="grow" data-tauri-drag-region />
      <div className="stat mono" title={voice?.error ?? undefined}>
        <span className={`live-dot${voice && voice.state !== 'error' && voice.state !== 'loading' && voice.wake ? '' : ' off'}`} />
        {!connected || !voice ? 'voice offline'
          : voice.state === 'loading' ? 'voice loading…'
          : voice.state === 'error' ? 'mic unavailable'
          : voice.state === 'listening' ? 'listening…'
          : voice.state === 'transcribing' ? 'transcribing…'
          : voice.wake ? 'say “Hey Jarvis”' : 'wake word off'}
      </div>
      <div className="stat mono"><span className={`live-dot${connected && stats?.ollama ? '' : ' off'}`} />{stats?.model ?? 'offline'}</div>
      <div className="stat mono">CPU {stats?.cpu ?? '--'}% · RAM {stats?.ram ?? '--'}%</div>
      <DotMatrix value={`${pad2(h)}:${pad2(now.getMinutes())}`} dot={3.2} gap={1.6} />
      <button className="icon-btn" onClick={onWake} disabled={!voice} aria-label={voice?.wake ? 'Turn off “Hey Jarvis” wake word' : 'Turn on “Hey Jarvis” wake word'} title={voice?.wake ? 'Wake word on' : 'Wake word off'}>
        {voice?.wake ? <Icon.ear /> : <Icon.earOff />}
      </button>
      <button className="icon-btn" onClick={onSpeak} disabled={!voice} aria-label={`Spoken replies: ${SPEAK_LABEL[voice?.speak ?? 'voice']}. Change`} title={SPEAK_LABEL[voice?.speak ?? 'voice']}>
        {voice?.speak === 'never' ? <Icon.voiceOff /> : <Icon.voice style={voice?.speak === 'always' ? { color: 'var(--accent)' } : undefined} />}
      </button>
      <button className="icon-btn" onClick={onMute} aria-label={muted ? 'Unmute interface sounds' : 'Mute interface sounds'} title="Interface sounds">{muted ? <Icon.mute /> : <Icon.sound />}</button>
      <button className="icon-btn" data-theme-btn onClick={onTheme} aria-label="Appearance" title="Appearance">{theme === 'light' ? <Icon.sun /> : <Icon.moon />}</button>
    </header>
  );
}

/* ───────── Launcher rail ───────── */
const LAUNCH: [string, string][] = [
  ['core', 'Core'], ['todo', 'To-do'], ['notes', 'Notes'], ['news', 'News'], ['tv', 'Live TV'], ['agents', 'Agents'], ['calendar', 'Calendar'], ['weather', 'Weather'], ['pc', 'Home PC'], ['projects', 'Projects'],
  ['tasks', 'Tasks'], ['timer', 'Timer · 5 min'], ['clock', 'Clock'], ['system', 'System'], ['activity', 'Activity'],
];

export function Rail({ ws, act, onToast }: { ws: Workspace | null; act: Jarvis['act']; onToast: (m: string) => void }) {
  const [menu, setMenu] = useState<null | 'arrange' | 'layouts'>(null);
  const [name, setName] = useState('');
  const pop = useRef<HTMLDivElement>(null);
  const open = new Set(ws?.windows.map((w) => w.type));

  useEffect(() => {
    if (!menu) return;
    const close = (e: PointerEvent) => { if (!pop.current?.contains(e.target as Node) && !(e.target as HTMLElement).closest('.rail')) setMenu(null); };
    addEventListener('pointerdown', close);
    return () => removeEventListener('pointerdown', close);
  }, [menu]);

  const launch = (kind: string) => {
    sound.play('click');
    act('open', kind === 'timer' ? { kind, minutes: 5, label: 'Timer' } : { kind });
  };

  return (
    <>
      <nav className="rail glass" aria-label="Windows">
        {LAUNCH.map(([k, label]) => {
          const I = WIN_ICON[k];
          return (
            <button key={k} className={`rail-btn${open.has(k) ? ' on' : ''}`} onClick={() => launch(k)} onMouseEnter={() => sound.play('hover')} aria-label={`Open ${label}`}>
              <I width={18} height={18} /><span className="tip">{label}</span>
            </button>
          );
        })}
        <span className="sep" />
        <button className="rail-btn" onClick={() => { setMenu(menu === 'arrange' ? null : 'arrange'); sound.play('click'); }} aria-label="Arrange windows">
          <Icon.grid /><span className="tip">Arrange</span>
        </button>
        <button className="rail-btn" onClick={() => { setMenu(menu === 'layouts' ? null : 'layouts'); sound.play('click'); }} aria-label="Saved layouts">
          <Icon.layers /><span className="tip">Layouts</span>
        </button>
        <span className="grow" />
        <button className="rail-btn" disabled={!ws?.can_undo} onClick={() => { act('undo'); sound.play('undo'); }} aria-label="Undo">
          <Icon.undo /><span className="tip">Undo</span>
        </button>
        <button className="rail-btn" disabled={!ws?.can_redo} onClick={() => { act('redo'); sound.play('undo'); }} aria-label="Redo">
          <Icon.redo /><span className="tip">Redo</span>
        </button>
      </nav>

      {menu === 'arrange' && (
        <div className="popover glass" ref={pop} style={{ top: 'calc(72px + 10px + 15 * 44px)' }}>
          <h5>Arrange</h5>
          {[['grid', 'Grid'], ['columns', 'Columns'], ['focus', 'Focus on core'], ['stack', 'Stack']].map(([k, l]) => (
            <div className="row" key={k}><button className="item" onClick={() => { act('arrange', { layout: k }); sound.play('arrange'); setMenu(null); }}>{l}</button></div>
          ))}
          <div className="row"><button className="item" onClick={() => { act('reset_layout'); sound.play('arrange'); setMenu(null); }}>Reset to default</button></div>
        </div>
      )}
      {menu === 'layouts' && (
        <div className="popover glass" ref={pop} style={{ top: 'calc(72px + 10px + 16 * 44px)' }}>
          <h5>Saved layouts</h5>
          {!ws?.layouts.length && <div className="empty">None yet. Save the current one:</div>}
          {ws?.layouts.map((l) => (
            <div className="row" key={l}>
              <button className="item" onClick={() => { act('load_layout', { name: l }); sound.play('layout'); setMenu(null); }}>{l}</button>
              <button className="icon-btn" style={{ width: 26, height: 26 }} aria-label={`Delete layout ${l}`} onClick={() => act('delete_layout', { name: l })}><Icon.x width={11} height={11} /></button>
            </div>
          ))}
          <form className="row" style={{ marginTop: 8 }} onSubmit={(e) => {
            e.preventDefault();
            if (!name.trim()) return;
            act('save_layout', { name: name.trim() }); sound.play('check'); onToast(`Saved layout “${name.trim()}”`); setName('');
          }}>
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name this layout" />
          </form>
        </div>
      )}
    </>
  );
}
