import { useCallback, useEffect, useRef, useState } from 'react';
import { sound } from './sound';

export const CORE_WS: string = import.meta.env.VITE_CORE_WS ?? 'ws://127.0.0.1:8765/ws';

export type CoreState = 'offline' | 'idle' | 'listening' | 'thinking' | 'speaking';

export type ToolStep = { name: string; args: Record<string, unknown>; status: 'running' | 'done' | 'error'; result?: string };

export type Msg = {
  id: string;
  role: 'user' | 'assistant' | 'error';
  text: string;
  streaming?: boolean;
  tools?: ToolStep[];
  stats?: { tokens?: number; tps?: number; first_token_ms?: number; total_ms?: number; cancelled?: boolean };
};

export type Stats = { cpu: number; ram: number; ram_used_gb: number; ollama: boolean; model: string; model_loaded: boolean; tps: number };

export type Win = { id: string; type: string; title: string; x: number; y: number; w: number; h: number; z: number; props: Record<string, any> };
export type Todo = { id: string; text: string; done: boolean; list: string; created: number };
export type Note = { id: string; title: string; content: string; updated: number };
export type Task = { id: string; text: string; done: boolean; due: string | null };
export type Project = { id: string; name: string; description: string; status: string; tasks: Task[] };
export type NewsFeed = { source: string; label: string; items: { title: string; url: string; summary: string }[]; fetched: number; error: string | null };
export type Job = { id: string; kind: string; title: string; status: 'running' | 'done' | 'failed' | 'cancelled'; step: string; started: number; finished: number | null; result: string | null };
export type CalEvent = { id: string; title: string; start: string; end: string; notes: string };
export type Sched = { id: string; kind: 'reminder' | 'routine' | 'claude'; text: string; name?: string; next: string; repeat: string; enabled: boolean };
export type Alert = { id: string; title: string; text: string; at: number };
export type Approval = { id: string; title: string; detail: string; source: string; at: number; expires: number };
export type TvSource = { kind: 'hls'; url: string } | { kind: 'youtube'; video: string | null; error: string | null };
export type Workspace = {
  windows: Win[]; todos: Todo[]; notes: Note[]; projects: Project[]; layouts: string[];
  can_undo: boolean; can_redo: boolean; news?: Record<string, NewsFeed>;
  pc?: { linked: boolean; connected: boolean; online: boolean; info?: { host: string; os: string; cpu: number; ram: number; jobs: { id: string; title: string; step: string }[]; telegram: boolean; at: number } };
  jobs?: Job[]; events?: CalEvent[]; schedules?: Sched[];
  home?: { name: string; label: string; lat: number; lon: number } | null;
  weather?: Weather; weather_places?: Record<string, Weather>;
  tv?: { channels: { id: string; name: string; group: string; kind: string }[]; resolved: Record<string, TvSource> };
};

export type Weather = {
  place: { name: string; label: string }; fetched: number; error: string | null;
  now: { temp: number; feels: number; humidity: number; wind: number; text: string; icon: string; day: boolean };
  hourly: { time: string; temp: number; rain: number; icon: string }[];
  daily: { date: string; hi: number; lo: number; rain: number; text: string; icon: string; sunrise: string; sunset: string }[];
};

export type Theme = { base: 'blueprint' | 'graphite' | 'light'; accent: string; glass: number; grid: boolean };
export type Brain = { provider: 'local' | 'claude' | 'openai'; model: string; effort: string };
export type UiPrefs = {
  theme: Theme; themes: Record<string, Theme>;
  brain?: Brain; keys?: { anthropic: boolean; openai: boolean; elevenlabs?: boolean }; claude_models?: [string, string][];
  tts?: { engine: 'local' | 'elevenlabs'; voice: string }; eleven_voices?: [string, string][];
  openai_models?: string[]; openai_error?: string | null;
};

export type VoiceStatus = { state: 'loading' | 'ready' | 'listening' | 'transcribing' | 'off' | 'error'; wake: boolean; speak: 'voice' | 'always' | 'never'; error: string | null; pause?: number };

export type LogItem = { id: string; time: Date; text: string; tag: string; tone?: 'lime' | 'bad' };

const uid = () => Math.random().toString(36).slice(2, 10);

/** Connection to Jarvis Core: chat streaming, workspace sync, live stats. */
export function useJarvis() {
  const [state, setState] = useState<CoreState>('offline');
  const [connected, setConnected] = useState(false);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [log, setLog] = useState<LogItem[]>([]);
  const [replies, setReplies] = useState(0);
  const [voice, setVoice] = useState<VoiceStatus | null>(null);
  const [ui, setUi] = useState<UiPrefs | null>(null);
  /** Jarvis asked to enter/leave desktop mode (handled by the Mac app). */
  const [desktopReq, setDesktopReq] = useState<{ on: boolean; at: number } | null>(null);
  const [speaking, setSpeaking] = useState(false);
  const [notice, setNotice] = useState<{ text: string; at: number } | null>(null);
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  /** Live audio loudness 0..1 (mic while listening, Jarvis's voice while speaking). Read by the orb each frame. */
  const level = useRef(0);
  const voiceRef = useRef<VoiceStatus | null>(null);
  const ws = useRef<WebSocket | null>(null);
  const everConnected = useRef(false);
  const lastTick = useRef(0);
  const isOpen = useRef(false);
  const streamingId = useRef<string | null>(null);

  const addLog = useCallback((text: string, tag: string, tone?: LogItem['tone']) => {
    setLog((l) => [{ id: uid(), time: new Date(), text, tag, tone }, ...l].slice(0, 12));
  }, []);

  /** Upsert the assistant message for a reply id. */
  const patchReply = (id: string, fn: (m: Msg) => Msg) =>
    setMessages((ms) => {
      const i = ms.findIndex((m) => m.id === id && m.role === 'assistant');
      if (i === -1) return [...ms, fn({ id, role: 'assistant', text: '', streaming: true, tools: [] })];
      const copy = ms.slice();
      copy[i] = fn(copy[i]);
      return copy;
    });

  useEffect(() => {
    let closed = false;
    let retry: ReturnType<typeof setTimeout>;
    let delay = 500;

    const connect = () => {
      const sock = new WebSocket(CORE_WS);
      ws.current = sock;
      sock.onopen = () => {
        delay = 500;
        isOpen.current = true;
        setConnected(true);
        setApprovals([]); // Core re-sends any that are still waiting
        setState('idle');
        sound.play(everConnected.current ? 'connect' : 'boot');
        addLog(everConnected.current ? 'Reconnected to Jarvis Core' : 'Jarvis Core online', 'system', 'lime');
        everConnected.current = true;
      };
      sock.onmessage = (ev) => {
        const m = JSON.parse(ev.data);
        switch (m.type) {
          case 'stats':
            setStats(m);
            break;
          case 'workspace':
            setWorkspace(m.state);
            break;
          case 'user':
            setMessages((ms) => (ms.some((x) => x.id === `u-${m.id}`) ? ms : [...ms, { id: `u-${m.id}`, role: 'user', text: m.source && m.source !== 'you' ? `⟳ ${m.source}\n${m.text}` : m.text }]));
            streamingId.current = null;
            if (m.voice) addLog(`Heard: ${m.text}`, 'voice', 'lime');
            break;
          case 'reset':
            setMessages([]);
            break;
          case 'voice':
            {
              const prev = voiceRef.current;
              if (m.state === 'listening' && prev?.state !== 'listening') sound.play('tool', { volume: 0.7 });
              if (m.state === 'error' && m.error && prev?.error !== m.error) {
                setNotice({ text: m.error, at: Date.now() });
                addLog(m.error, 'voice', 'bad');
              }
              const next: VoiceStatus = { state: m.state, wake: m.wake, speak: m.speak ?? prev?.speak ?? 'voice', error: m.error, pause: m.pause ?? prev?.pause };
              voiceRef.current = next;
              setVoice(next);
            }
            break;
          case 'ui':
            setUi((u) => ({ ...u, theme: m.theme, themes: m.themes ?? {}, brain: m.brain, keys: m.keys, claude_models: m.claude_models, tts: m.tts, eleven_voices: m.eleven_voices }));
            break;
          case 'openai_models':
            setUi((u) => (u ? { ...u, openai_models: m.models, openai_error: m.error } : u));
            break;
          case 'desktop_mode':
            setDesktopReq({ on: !!m.on, at: Date.now() });
            break;
          case 'level':
            level.current = m.value;
            break;
          case 'approval':
            setApprovals((a) => (a.some((x) => x.id === m.id) ? a : [...a, m as Approval]));
            sound.play('open');
            addLog(`Needs approval: ${m.title}`, m.source ?? 'jarvis', 'lime');
            break;
          case 'notify':
            setAlerts((a) => [...a, { id: uid(), title: m.title, text: m.text, at: Date.now() }].slice(-4));
            sound.play('timerDone');
            addLog(`${m.title}: ${m.text}`, 'schedule', 'lime');
            break;
          case 'approval_done':
            setApprovals((a) => a.filter((x) => x.id !== m.id));
            break;
          case 'speaking':
            setSpeaking(m.on);
            if (!m.on) level.current = 0;
            break;
          case 'heard':
            if (!m.text && m.reason !== 'echo') { // 'echo' = it only heard itself: nothing to say
              setNotice({ text: m.reason === 'silence' ? 'I didn’t hear anything.' : 'Sorry, I didn’t catch that.', at: Date.now() });
              sound.play('cancel');
            }
            break;
          case 'state':
            setState(m.state);
            if (m.state === 'thinking') sound.play('thinking');
            break;
          case 'delta':
            if (streamingId.current !== m.id && m.text.trim()) {
              streamingId.current = m.id;
              sound.play('receive');
            }
            patchReply(m.id, (x) => ({ ...x, text: x.text + m.text }));
            if (performance.now() - lastTick.current > 90) {
              lastTick.current = performance.now();
              sound.play('hover', { volume: 0.5, minGapMs: 80 });
            }
            break;
          case 'retract':
            patchReply(m.id, (x) => ({ ...x, text: '' }));
            streamingId.current = null;
            break;
          case 'tool': {
            const step: ToolStep = { name: m.name, args: m.args, status: m.status, result: m.result };
            patchReply(m.id, (x) => {
              const tools = [...(x.tools ?? [])];
              const i = tools.findIndex((t) => t.name === step.name && t.status === 'running');
              if (step.status !== 'running' && i !== -1) tools[i] = step;
              else tools.push(step);
              return { ...x, tools };
            });
            if (m.status === 'running') sound.play('tool', { minGapMs: 120 });
            if (m.status === 'done') addLog(m.result ?? m.name, m.name.replace(/_/g, ' '), 'lime');
            if (m.status === 'error') addLog(m.result ?? m.name, m.name.replace(/_/g, ' '), 'bad');
            break;
          }
          case 'done':
            patchReply(m.id, (x) => ({ ...x, streaming: false, stats: m.stats }));
            if (!m.stats?.cancelled) {
              setReplies((r) => r + 1);
              sound.play('complete');
            }
            break;
          case 'error':
            setMessages((ms) => [...ms, { id: uid(), role: 'error', text: m.message }]);
            addLog(`Error: ${m.message}`, 'core', 'bad');
            sound.play('error');
            break;
        }
      };
      sock.onclose = () => {
        if (ws.current === sock) ws.current = null;
        if (isOpen.current && !closed) {
          addLog('Lost connection to Jarvis Core', 'system', 'bad');
          sound.play('error');
        }
        isOpen.current = false;
        setConnected(false);
        setState('offline');
        if (!closed) {
          retry = setTimeout(connect, delay);
          delay = Math.min(delay * 2, 5000);
        }
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      ws.current?.close();
    };
  }, [addLog]);

  const raw = (msg: object) => {
    if (ws.current?.readyState !== WebSocket.OPEN) return false;
    ws.current.send(JSON.stringify(msg));
    return true;
  };

  const send = useCallback(
    (text: string) => {
      const t = text.trim();
      if (!t || ws.current?.readyState !== WebSocket.OPEN) return false;
      const id = uid();
      streamingId.current = null;
      setMessages((ms) => [...ms, { id: `u-${id}`, role: 'user', text: t }]);
      raw({ type: 'chat', id, text: t });
      sound.play('send');
      return true;
    },
    [],
  );

  /** Desktop change made by the user (drag, click, type). */
  const act = useCallback((action: string, payload: Record<string, unknown> = {}) => raw({ type: 'action', action, ...payload }), []);

  const cancel = useCallback(() => {
    raw({ type: 'cancel' });
    sound.play('cancel');
  }, []);

  /** Voice controls: listen / stop / cancel / shush / settings. */
  const voiceCmd = useCallback((action: string, extra: Record<string, unknown> = {}) => raw({ type: 'voice', action, ...extra }), []);

  /** Appearance: set / save / load / delete / reset a theme. */
  const uiCmd = useCallback((action: string, extra: Record<string, unknown> = {}) => raw({ type: 'ui', action, ...extra }), []);

  /** Answer an Approve / Deny prompt. */
  const approve = useCallback((id: string, ok: boolean) => {
    raw({ type: 'approve', id, ok });
    setApprovals((a) => a.filter((x) => x.id !== id));
    sound.play(ok ? 'check' : 'cancel');
  }, []);

  const reset = useCallback(() => {
    raw({ type: 'reset' });
    setMessages([]);
  }, []);

  // One combined state for the orb and labels: voice activity wins over text activity.
  const coreState: CoreState = !connected ? 'offline'
    : voice?.state === 'listening' ? 'listening'
    : voice?.state === 'transcribing' ? 'thinking'
    : speaking ? 'speaking'
    : state;

  return { state: coreState, connected, messages, stats, workspace, log, addLog, replies, send, act, cancel, reset,
    voice, speaking, level, notice, voiceCmd, approvals, approve, ui, uiCmd, desktopReq,
    alerts, dismissAlert: (id: string) => setAlerts((a) => a.filter((x) => x.id !== id)) };
}

export type Jarvis = ReturnType<typeof useJarvis>;
