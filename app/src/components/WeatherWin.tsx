import { useState } from 'react';
import { DotMatrix } from '../lib/DotMatrix';
import type { Jarvis, Weather, Win, Workspace } from '../lib/useJarvis';

type Act = Jarvis['act'];

const s = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.4, strokeLinecap: 'round', strokeLinejoin: 'round' } as const;

/** Thin-line weather glyphs, keyed by the icon names Jarvis Core sends. */
export function WxIcon({ name, day = true, size = 18 }: { name: string; day?: boolean; size?: number }) {
  const cloud = <path d="M7 18h10a4 4 0 0 0 .4-8A6 6 0 0 0 6 11a3.5 3.5 0 0 0 1 7z" />;
  const drops = (n: number) => [...Array(n)].map((_, i) => <path key={i} d={`M${8 + i * 4} 20.5l-1 2`} />);
  const body: Record<string, React.ReactNode> = {
    sun: day
      ? <><circle cx="12" cy="12" r="4" /><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M5.6 18.4L7 17M17 7l1.4-1.4" /></>
      : <path d="M19 14.5A7.5 7.5 0 0 1 9.5 5 7.5 7.5 0 1 0 19 14.5z" />,
    partly: <><path d="M8.5 5.5a4 4 0 0 1 6.9 2.4" opacity=".7" /><path d="M8 19h9a3.5 3.5 0 0 0 .3-7A5 5 0 0 0 7.6 13 3 3 0 0 0 8 19z" /></>,
    cloud,
    fog: <path d="M4 9h16M6 13h12M4 17h16" />,
    drizzle: <><g transform="translate(0 -3)">{cloud}</g>{drops(2)}</>,
    rain: <><g transform="translate(0 -3)">{cloud}</g>{drops(3)}</>,
    snow: <><g transform="translate(0 -3)">{cloud}</g><path d="M8 20.5h.01M12 21.5h.01M16 20.5h.01" strokeWidth={2.4} /></>,
    storm: <><g transform="translate(0 -3)">{cloud}</g><path d="M12.5 15.5l-2 3.5h3l-2 3.5" /></>,
  };
  return <svg viewBox="0 0 24 24" width={size} height={size} {...s}>{body[name] ?? cloud}</svg>;
}

const hour = (t: string) => t.slice(11, 13);
const weekday = (d: string, i: number) => (i === 0 ? 'Today' : new Date(`${d}T12:00`).toLocaleDateString('en-US', { weekday: 'short' }));

function HomeForm({ act, label }: { act: Act; label: string }) {
  const [v, setV] = useState('');
  return (
    <form className="add-row" onSubmit={(e) => { e.preventDefault(); if (v.trim()) { act('weather_home', { place: v.trim() }); setV(''); } }}>
      <input value={v} onChange={(e) => setV(e.target.value)} placeholder={label} aria-label="Home city" />
    </form>
  );
}

export function WeatherWin({ win, ws, act }: { win: Win; ws: Workspace; act: Act }) {
  const place = (win.props as { place?: { name: string } }).place;
  const data: Weather | undefined = place ? ws.weather_places?.[place.name] : ws.weather;
  const [edit, setEdit] = useState(false);

  if (!place && !ws.home) {
    return (
      <div>
        <div className="empty-note">Where’s home? Jarvis uses it for the weather and your morning briefing.</div>
        <HomeForm act={act} label="Your city, e.g. Madrid" />
      </div>
    );
  }
  if (!data) return <div className="empty-note">Loading the forecast…</div>;

  const n = data.now;
  const hours = data.hourly.slice(0, 12);
  const lo = Math.min(...hours.map((h) => h.temp)), hi = Math.max(...hours.map((h) => h.temp));
  const y = (t: number) => 30 - ((t - lo) / Math.max(1, hi - lo)) * 22;
  const line = hours.map((h, i) => `${i ? 'L' : 'M'}${i * 20 + 10},${y(h.temp)}`).join(' ');
  const wLo = Math.min(...data.daily.map((d) => d.lo)), wHi = Math.max(...data.daily.map((d) => d.hi));

  return (
    <div className="wx">
      <div className="wx-head">
        <span className="wx-place">{data.place.label}</span>
        {!place && <button className="wx-link" onClick={() => setEdit((e) => !e)}>{edit ? 'cancel' : 'change'}</button>}
        <button className="wx-link" onClick={() => act('weather_refresh')} title={`Updated ${new Date(data.fetched * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`}>refresh</button>
      </div>
      {edit && <HomeForm act={(a, p) => { setEdit(false); return act(a, p); }} label="New home city" />}
      {data.error && <div className="empty-note">{data.error}</div>}

      <div className="wx-now">
        <span className="wx-big"><WxIcon name={n.icon} day={n.day} size={34} /></span>
        <DotMatrix value={`${n.temp}`} dot={5} gap={2} />
        <span className="wx-deg">°C</span>
        <div className="wx-now-txt">
          <b>{n.text}</b>
          <span className="mono">feels {n.feels}° · {n.humidity}% · {n.wind} km/h</span>
          <span className="mono">↑{data.daily[0].hi}° ↓{data.daily[0].lo}° · sunset {data.daily[0].sunset}</span>
        </div>
      </div>

      <svg className="wx-hours" viewBox="0 0 240 64" preserveAspectRatio="none" aria-label="Next 12 hours">
        {hours.map((h, i) => h.rain > 0 && <rect key={i} x={i * 20 + 4} width={12} y={64 - 14 * (h.rain / 100) - 14} height={14 * (h.rain / 100)} rx={2} className="wx-rain" />)}
        <path d={line} className="wx-line" />
        {hours.map((h, i) => (
          <g key={h.time}>
            <circle cx={i * 20 + 10} cy={y(h.temp)} r={1.6} className="wx-dot" />
            {i % 2 === 0 && <text x={i * 20 + 10} y={y(h.temp) - 5} className="wx-t">{h.temp}°</text>}
            {i % 2 === 0 && <text x={i * 20 + 10} y={62} className="wx-h">{hour(h.time)}</text>}
          </g>
        ))}
      </svg>

      <div className="wx-days">
        {data.daily.slice(0, 6).map((d, i) => (
          <div className="wx-day" key={d.date}>
            <span className="wx-dn">{weekday(d.date, i)}</span>
            <WxIcon name={d.icon} size={15} />
            <span className="mono wx-rp">{d.rain >= 20 ? `${d.rain}%` : ''}</span>
            <span className="mono wx-lo">{d.lo}°</span>
            <div className="wx-range"><i style={{ left: `${((d.lo - wLo) / Math.max(1, wHi - wLo)) * 100}%`, right: `${100 - ((d.hi - wLo) / Math.max(1, wHi - wLo)) * 100}%` }} /></div>
            <span className="mono">{d.hi}°</span>
          </div>
        ))}
      </div>
    </div>
  );
}
