import { useCallback, useEffect, useRef, useState } from 'react';
import { useJarvis, type Win } from './lib/useJarvis';
import { sound } from './lib/sound';
import { Background } from './components/Background';
import { Desk } from './components/Desk';
import { Rail, TopBar } from './components/Chrome';
import { Dock } from './components/Dock';
import {
  ActivityWin, ClockWin, CoreWin, NewsWin, NotesWin, ProjectsWin, SystemWin, TasksWin, TimerWin, TodoWin,
} from './components/Windows';
import { TvWin } from './components/TvWin';
import { WeatherWin } from './components/WeatherWin';
import { Approvals } from './components/Approvals';
import { AgentsWin, Alerts, CalendarWin, PcWin } from './components/Agents';
import { ThemePanel } from './components/ThemePanel';
import { applyTheme, cachedTheme, getDesktopMode, isNative, onNative, setDesktopMode } from './lib/native';

export default function App() {
  const [look0] = useState(cachedTheme);
  const [themeOpen, setThemeOpen] = useState(false);
  const [desktop, setDesktop] = useState(false);
  const [muted, setMuted] = useState(sound.muted);
  const [toast, setToast] = useState<string | null>(null);
  const [coreAt, setCoreAt] = useState<{ x: number; y: number } | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const j = useJarvis();

  // Jarvis Core not answering for a few seconds: say so plainly instead of looking normal.
  const [coreDown, setCoreDown] = useState(false);
  useEffect(() => {
    if (j.connected) { setCoreDown(false); return; }
    const t = setTimeout(() => setCoreDown(true), 2500);
    return () => clearTimeout(t);
  }, [j.connected]);

  const look = j.ui?.theme ?? look0;
  const theme = look.base;
  useEffect(() => applyTheme(look), [look]);

  // Desktop mode (Mac app): Jarvis fills the screen behind your other windows.
  useEffect(() => {
    document.documentElement.classList.toggle('desktop-mode', desktop);
  }, [desktop]);
  useEffect(() => {
    void getDesktopMode().then(setDesktop);
    return onNative<boolean>('jarvis://desktop', setDesktop);
  }, []);
  const toggleDesktop = useCallback((on: boolean) => {
    if (!isNative) return false;
    void setDesktopMode(on).then(setDesktop).catch((e) => say(`Desktop mode failed: ${e}`));
    return true;
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (j.desktopReq && !toggleDesktop(j.desktopReq.on)) say('Desktop mode works in the Jarvis Mac app');
  }, [j.desktopReq]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if ('__TAURI_INTERNALS__' in window) document.documentElement.classList.add('native');
    void sound.init();
    const unlock = () => sound.unlock();
    addEventListener('pointerdown', unlock);
    addEventListener('keydown', unlock);
    return () => { removeEventListener('pointerdown', unlock); removeEventListener('keydown', unlock); };
  }, []);

  // ⌘Z / ⇧⌘Z undo and redo desktop changes (when not typing in a field).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement)?.closest('input, textarea');
      if (typing || !(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== 'z') return;
      e.preventDefault();
      j.act(e.shiftKey ? 'redo' : 'undo');
      sound.play('undo');
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [j.act]); // eslint-disable-line react-hooks/exhaustive-deps

  const say = useCallback((m: string) => {
    setToast(m);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast(null), 2200);
  }, []);

  // Mic button / ⌘J: talk, finish talking early, or interrupt Jarvis and talk.
  const onMic = useCallback(() => {
    const v = j.voice;
    if (!v || v.state === 'loading') { say('Voice is still loading…'); return; }
    if (v.state === 'error') { say(v.error ?? 'Microphone unavailable'); sound.play('error'); return; }
    if (v.state === 'listening') j.voiceCmd('stop');
    else j.voiceCmd('listen');
  }, [j.voice, j.voiceCmd, say]); // eslint-disable-line react-hooks/exhaustive-deps

  // ⌥Space / "Talk to Jarvis" in the menu bar.
  const micRef = useRef(onMic);
  micRef.current = onMic;
  useEffect(() => onNative('jarvis://listen', () => {
    if (j.voice?.state !== 'listening') micRef.current();
  }), [j.voice?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'j') { e.preventDefault(); onMic(); }
      if (e.key === 'Escape' && j.voice?.state === 'listening') j.voiceCmd('cancel');
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [onMic, j.voice?.state]); // eslint-disable-line react-hooks/exhaustive-deps

  // Show voice notices (didn't catch that, mic errors) as toasts.
  useEffect(() => { if (j.notice) say(j.notice.text); }, [j.notice, say]);
  const lastStats = [...j.messages].reverse().find((m) => m.role === 'assistant' && m.stats && !m.stats.cancelled)?.stats;

  // Live TV turns itself down while you're talking to Jarvis or Jarvis is talking.
  const duck = j.speaking || j.voice?.state === 'listening' || j.voice?.state === 'transcribing';

  const render = (w: Win) => {
    const ws = j.workspace!;
    switch (w.type) {
      case 'core': return <CoreWin state={j.state} theme={theme} level={j.level} />;
      case 'system': return <SystemWin stats={j.stats} firstTokenMs={lastStats?.first_token_ms ?? null} />;
      case 'activity': return <ActivityWin items={j.log} />;
      case 'todo': return <TodoWin ws={ws} act={j.act} />;
      case 'notes': return <NotesWin win={w} ws={ws} act={j.act} />;
      case 'news': return <NewsWin win={w} ws={ws} act={j.act} />;
      case 'projects': return <ProjectsWin ws={ws} act={j.act} />;
      case 'tasks': return <TasksWin ws={ws} act={j.act} />;
      case 'timer': return <TimerWin win={w} act={j.act} />;
      case 'clock': return <ClockWin />;
      case 'agents': return <AgentsWin ws={ws} act={j.act} />;
      case 'pc': return <PcWin ws={ws} act={j.act} />;
      case 'calendar': return <CalendarWin ws={ws} act={j.act} />;
      case 'weather': return <WeatherWin win={w} ws={ws} act={j.act} />;
      case 'tv': return <TvWin win={w} ws={ws} act={j.act} duck={duck} />;
      default: return <div className="empty-note">Unknown window type “{w.type}”.</div>;
    }
  };

  return (
    <>
      <Background origin={coreAt} state={j.state} />
      <TopBar
        state={j.state} connected={j.connected} stats={j.stats} theme={theme}
        onTheme={() => { setThemeOpen((o) => !o); sound.play('click'); }}
        muted={muted}
        onMute={() => { const m = !muted; sound.setMuted(m); setMuted(m); if (!m) sound.play('toggle'); }}
        voice={j.voice}
        onWake={() => {
          const on = !j.voice?.wake;
          j.voiceCmd('settings', { wake: on }); sound.play('toggle');
          say(on ? 'Listening for “Hey Jarvis”' : 'Wake word off. Use ⌘J or the mic button to talk.');
        }}
        onSpeak={() => {
          const order = ['voice', 'always', 'never'] as const;
          const next = order[(order.indexOf(j.voice?.speak ?? 'voice') + 1) % 3];
          j.voiceCmd('settings', { speak: next }); sound.play('toggle');
          say(next === 'voice' ? 'Jarvis speaks when you talk to it' : next === 'always' ? 'Jarvis speaks every reply' : 'Jarvis stays silent');
        }}
      />
      <Rail ws={j.workspace} act={j.act} onToast={say} />
      {j.workspace && (
        <Desk
          windows={j.workspace.windows}
          render={render}
          onMove={(id, g) => j.act('move', { id, ...g })}
          onFocus={(id) => j.act('focus', { id })}
          onClose={(id) => j.act('close', { id })}
          onCoreCenter={setCoreAt}
        />
      )}
      <Dock state={j.state} messages={j.messages} onSend={j.send} onStop={() => { j.cancel(); j.voiceCmd('shush'); }} onReset={j.reset} onMic={onMic} />
      {coreDown && (
        <div className="core-down glass" role="status">
          <span className="live-dot off" />
          <div>
            <b>Starting Jarvis Core…</b>
            <span>{isNative
              ? 'The first start loads the voice models and can take about 20 seconds. If it doesn’t come up, use Restart Jarvis Core in the menu bar.'
              : 'Jarvis Core isn’t running. Start it with ./jarvis.sh, or open the Jarvis app.'}</span>
          </div>
        </div>
      )}
      {themeOpen && j.ui && (
        <ThemePanel ui={j.ui} uiCmd={j.uiCmd} desktop={desktop} onDesktop={toggleDesktop} onClose={() => setThemeOpen(false)}
          pause={j.voice?.pause ?? 1.8} onPause={(sec) => { j.voiceCmd('settings', { pause: sec }); sound.play('toggle'); }} />
      )}
      <Approvals items={j.approvals} onAnswer={j.approve} />
      <Alerts items={j.alerts} onDismiss={j.dismissAlert} />
      <div className={`toast glass${toast ? ' show' : ''}`} role="status">{toast}</div>
    </>
  );
}
