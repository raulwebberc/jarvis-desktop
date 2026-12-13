import { useEffect, useRef, useState } from 'react';
import { Icon } from './Icons';
import { sound } from '../lib/sound';
import type { Jarvis, Win, Workspace } from '../lib/useJarvis';

type Act = Jarvis['act'];
const DUCK = 0.15; // volume multiplier while you or Jarvis are talking
// Safari/WebKit (the Mac app) has a solid built-in HLS player; elsewhere hls.js is more reliable.
const NATIVE_HLS = /AppleWebKit/.test(navigator.userAgent) && !/Chrome|Chromium|Edg/.test(navigator.userAgent);

/** Live TV news. Starts muted; when unmuted it turns itself down while voice is active. */
export function TvWin({ win, ws, act, duck }: { win: Win; ws: Workspace; act: Act; duck: boolean }) {
  const channel: string = win.props.channel ?? 'dw';
  const [muted, setMuted] = useState<boolean>(win.props.muted ?? true);
  const [volume, setVolume] = useState<number>(win.props.volume ?? 0.8);
  const [picker, setPicker] = useState(false);
  const [status, setStatus] = useState<'tuning' | 'playing' | 'error'>('tuning');
  const [reload, setReload] = useState(0); // bump to reconnect
  const fails = useRef(0);
  const video = useRef<HTMLVideoElement>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const meta = ws.tv?.channels.find((c) => c.id === channel);
  const src = ws.tv?.resolved[channel];

  // Follow changes made by Jarvis (or another window).
  useEffect(() => setMuted(win.props.muted ?? true), [win.props.muted]);
  useEffect(() => setVolume(win.props.volume ?? 0.8), [win.props.volume]);

  // A YouTube channel that hasn't been looked up yet: ask Core for its live video.
  useEffect(() => {
    setStatus('tuning');
    fails.current = 0;
    if (!src) act('tv_channel', { id: win.id, channel });
  }, [channel, !!src]); // eslint-disable-line react-hooks/exhaustive-deps

  // HLS playback: native in the Mac app (WebKit), hls.js in other browsers.
  const hlsUrl = src?.kind === 'hls' ? src.url : undefined;
  useEffect(() => {
    const v = video.current;
    if (!v || !hlsUrl) return;
    let hls: { destroy(): void } | null = null;
    let dead = false;
    if (NATIVE_HLS && v.canPlayType('application/vnd.apple.mpegurl')) {
      v.src = hlsUrl;
      void v.play().catch(() => {});
    } else {
      void import('hls.js').then(({ default: Hls }) => {
        if (dead || !Hls.isSupported()) { if (!dead) setStatus('error'); return; }
        const h = new Hls({ lowLatencyMode: false, backBufferLength: 30 });
        h.on(Hls.Events.ERROR, (_e, d) => {
          if (!d.fatal) return;
          if (d.type === Hls.ErrorTypes.MEDIA_ERROR) h.recoverMediaError();
          else fail();
        });
        h.loadSource(hlsUrl);
        h.attachMedia(v);
        hls = h;
        void v.play().catch(() => {});
      });
    }
    return () => { dead = true; hls?.destroy(); v.removeAttribute('src'); v.load(); };
  }, [hlsUrl, reload]); // eslint-disable-line react-hooks/exhaustive-deps

  // Live streams hiccup: reconnect a few times quietly before showing an error.
  const fail = () => {
    if (fails.current >= 3) { setStatus('error'); return; }
    fails.current += 1;
    setStatus('tuning');
    setTimeout(() => setReload((r) => r + 1), 1500);
  };

  // Volume: smooth ramp so ducking doesn't jump.
  const target = muted ? 0 : volume * (duck ? DUCK : 1);
  useEffect(() => {
    const v = video.current;
    if (src?.kind === 'hls' && v) {
      v.muted = muted;
      // Timer (not animation frames) so it still fades when Jarvis is behind other windows.
      const from = v.volume, t0 = performance.now();
      const iv = setInterval(() => {
        const k = Math.min(1, (performance.now() - t0) / 350);
        v.volume = Math.max(0, Math.min(1, from + (target - from) * (1 - (1 - k) ** 3)));
        if (k >= 1) clearInterval(iv);
      }, 25);
      return () => clearInterval(iv);
    }
    if (src?.kind === 'youtube') ytVolume();
  }, [target, muted, src?.kind]); // eslint-disable-line react-hooks/exhaustive-deps

  const yt = (func: string, args: unknown[] = []) =>
    frame.current?.contentWindow?.postMessage(JSON.stringify({ event: 'command', func, args }), '*');
  const ytVolume = () => {
    yt(muted ? 'mute' : 'unMute');
    yt('setVolume', [Math.round(target * 100)]);
  };

  const save = (m: boolean, vol: number) => act('tv_sound', { id: win.id, muted: m, volume: vol });
  const toggleMute = () => { const m = !muted; setMuted(m); save(m, volume); sound.play('toggle'); };
  const tune = (id: string) => { setPicker(false); if (id !== channel) { act('tv_channel', { id: win.id, channel: id }); sound.play('click'); } };
  const list = ws.tv?.channels ?? [];
  const groups = [...new Set(list.map((c) => c.group))];
  const idx = list.findIndex((c) => c.id === channel);
  const flip = (d: number) => list.length && tune(list[(idx + d + list.length) % list.length].id);

  const error = src?.kind === 'youtube' && src.error ? src.error : status === 'error' ? 'Stream unavailable right now.' : null;
  const origin = encodeURIComponent(location.origin);

  return (
    <div className={`tv${status === 'playing' && !error ? ' live' : ''}`}>
      {src?.kind === 'hls' && (
        <video ref={video} playsInline autoPlay muted={muted} onPlaying={() => { fails.current = 0; setStatus('playing'); }} onWaiting={() => setStatus((s) => (s === 'error' ? s : 'tuning'))} onError={fail} />
      )}
      {src?.kind === 'youtube' && src.video && (
        <iframe
          ref={frame} key={src.video} title={meta?.name ?? 'Live TV'} allow="autoplay; encrypted-media"
          referrerPolicy="strict-origin-when-cross-origin"
          src={`https://www.youtube-nocookie.com/embed/${src.video}?autoplay=1&mute=1&controls=0&playsinline=1&enablejsapi=1&rel=0&iv_load_policy=3&disablekb=1&origin=${origin}`}
          onLoad={() => { setStatus('playing'); setTimeout(ytVolume, 600); setTimeout(ytVolume, 2000); }}
        />
      )}

      {status === 'tuning' && !error && <div className="tv-msg"><span className="tv-spin" />Tuning {meta?.name ?? ''}…</div>}
      {error && (
        <div className="tv-msg">
          <span>{error}</span>
          <button className="tv-pill" onClick={() => { setStatus('tuning'); fails.current = 0; setReload((r) => r + 1); act('tv_retry', { channel }); }}>Try again</button>
        </div>
      )}

      <div className="tv-bar">
        <button className="tv-pill name" onClick={() => { setPicker(!picker); sound.play('click'); }} aria-expanded={picker} aria-label="Choose channel">
          <i className="tv-live" />{meta?.name ?? 'Live TV'}
        </button>
        <button className="tv-btn" onClick={() => flip(-1)} aria-label="Previous channel"><Icon.chevL /></button>
        <button className="tv-btn" onClick={() => flip(1)} aria-label="Next channel"><Icon.chevR /></button>
        <span className="grow" />
        {duck && !muted && <span className="tv-duck mono">quiet</span>}
        <button className="tv-btn" onClick={toggleMute} aria-label={muted ? 'Unmute' : 'Mute'}>{muted ? <Icon.mute /> : <Icon.sound />}</button>
        <input
          className="tv-vol" type="range" min={0} max={1} step={0.01} value={muted ? 0 : volume} aria-label="Volume"
          style={{ ['--v' as string]: `${(muted ? 0 : volume) * 100}%` }}
          onChange={(e) => { const v = +e.target.value; setVolume(v); setMuted(v === 0); }}
          onPointerUp={(e) => { const v = +(e.target as HTMLInputElement).value; save(v === 0, v || volume); }}
          onKeyUp={(e) => { const v = +(e.target as HTMLInputElement).value; save(v === 0, v || volume); }}
        />
      </div>

      {picker && (
        <div className="tv-picker glass" role="listbox" aria-label="Channels">
          {groups.map((g) => (
            <div key={g}>
              <h5>{g === 'World' ? 'World news' : 'Business & markets'}</h5>
              {list.filter((c) => c.group === g).map((c) => (
                <button key={c.id} role="option" aria-selected={c.id === channel} className={c.id === channel ? 'on' : ''} onClick={() => tune(c.id)}>
                  {c.name}
                </button>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
