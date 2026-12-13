import { useEffect, useState } from 'react';
import { Icon } from './Icons';
import { sound } from '../lib/sound';
import type { Alert, CalEvent, Jarvis, Job, Sched, Workspace } from '../lib/useJarvis';

type Act = Jarvis['act'];
const KIND: Record<string, string> = { research: 'Research', claude: 'Claude', pc: 'Home PC' };

function ago(t: number) {
  const s = Math.max(0, Math.round(Date.now() / 1000 - t));
  return s < 60 ? `${s}s` : s < 3600 ? `${Math.round(s / 60)}m` : `${Math.round(s / 3600)}h`;
}

function when(iso: string) {
  const d = new Date(iso);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const day = Math.round((new Date(d).setHours(0, 0, 0, 0) - today.getTime()) / 86400000);
  const hm = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  if (day === 0) return `today ${hm}`;
  if (day === 1) return `tomorrow ${hm}`;
  return `${d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' })} ${hm}`;
}

/* ───── Agents: background jobs and what's scheduled ───── */
export function AgentsWin({ ws, act }: { ws: Workspace; act: Act }) {
  const [tab, setTab] = useState<'jobs' | 'scheduled'>('jobs');
  const [, tick] = useState(0);
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 1000); return () => clearInterval(t); }, []);
  const jobs = ws.jobs ?? [];
  const sched = ws.schedules ?? [];
  return (
    <div>
      <div className="news-tabs">
        <button className={tab === 'jobs' ? 'on' : ''} onClick={() => { setTab('jobs'); sound.play('click'); }}>Jobs{jobs.some((j) => j.status === 'running') ? ' ·' : ''}</button>
        <button className={tab === 'scheduled' ? 'on' : ''} onClick={() => { setTab('scheduled'); sound.play('click'); }}>Scheduled {sched.length ? sched.length : ''}</button>
      </div>
      {tab === 'jobs' && (jobs.length ? jobs.map((j) => <JobRow key={j.id} j={j} act={act} />)
        : <div className="empty-note">No jobs yet. Try “research the best budget headphones” or “ask Claude to…”.</div>)}
      {tab === 'scheduled' && (sched.length ? sched.map((x) => <SchedRow key={x.id} x={x} act={act} />)
        : <div className="empty-note">Nothing scheduled. Try “remind me at 5 to call mom” or “every weekday at 8, brief me on the news and my day”.</div>)}
    </div>
  );
}

function JobRow({ j, act }: { j: Job; act: Act }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={`job ${j.status}`}>
      <div className="job-head" onClick={() => j.result && setOpen(!open)} role={j.result ? 'button' : undefined}>
        <span className="job-dot" />
        <span className="job-kind mono">{KIND[j.kind] ?? j.kind}</span>
        <b>{j.title}</b>
        {j.status === 'running'
          ? <button className="job-x" aria-label="Cancel job" onClick={(e) => { e.stopPropagation(); act('job_cancel', { id: j.id }); sound.play('cancel'); }}><Icon.x width={11} height={11} /></button>
          : <span className="job-time mono">{ago(j.finished ?? j.started)}</span>}
      </div>
      <div className="job-step">{j.status === 'running' ? `${j.step} · ${ago(j.started)}` : j.status === 'done' ? (open ? '' : 'Done · click to preview') : j.step}</div>
      {open && j.result && <div className="job-result">{j.result}</div>}
    </div>
  );
}

function SchedRow({ x, act }: { x: Sched; act: Act }) {
  return (
    <div className="job">
      <div className="job-head">
        <Icon.clock width={12} height={12} style={{ color: 'var(--muted)', flex: 'none' }} />
        <span className="job-kind mono">{x.kind === 'reminder' ? 'Reminder' : x.kind === 'claude' ? 'Claude' : 'Routine'}</span>
        <b>{x.name || x.text}</b>
        <button className="job-x" aria-label="Cancel" onClick={() => { act('schedule_cancel', { id: x.id }); sound.play('cancel'); }}><Icon.x width={11} height={11} /></button>
      </div>
      <div className="job-step">{when(x.next)}{x.repeat !== 'none' ? ` · ${x.repeat}` : ''}{x.kind !== 'reminder' && x.name ? ` · “${x.text}”` : ''}</div>
    </div>
  );
}

/* ───── Calendar: Jarvis's own agenda ───── */
export function CalendarWin({ ws, act }: { ws: Workspace; act: Act }) {
  const [offset, setOffset] = useState(0); // weeks from now
  const start = new Date(); start.setHours(0, 0, 0, 0); start.setDate(start.getDate() + offset * 7);
  const days = Array.from({ length: 7 }, (_, i) => { const d = new Date(start); d.setDate(d.getDate() + i); return d; });
  const key = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const events = ws.events ?? [];
  const byDay = (d: Date) => events.filter((e) => e.start.slice(0, 10) === key(d));
  const n = new Date();
  const now = `${key(n)}T${String(n.getHours()).padStart(2, '0')}:${String(n.getMinutes()).padStart(2, '0')}`; // local, like the events
  return (
    <div>
      <div className="cal-nav">
        <button className="tv-btn cal-arrow" aria-label="Previous week" onClick={() => setOffset(offset - 1)}><Icon.chevL /></button>
        <span className="mono">{days[0].toLocaleDateString([], { month: 'short', day: 'numeric' })} – {days[6].toLocaleDateString([], { month: 'short', day: 'numeric' })}</span>
        <button className="tv-btn cal-arrow" aria-label="Next week" onClick={() => setOffset(offset + 1)}><Icon.chevR /></button>
        {offset !== 0 && <button className="cal-today" onClick={() => setOffset(0)}>Today</button>}
      </div>
      {days.map((d) => {
        const list = byDay(d);
        const isToday = key(d) === key(new Date());
        return (
          <div key={key(d)} className={`cal-day${isToday ? ' today' : ''}`}>
            <div className="subhead"><span>{isToday ? 'Today' : d.toLocaleDateString([], { weekday: 'long' })}</span><span>{d.toLocaleDateString([], { month: 'short', day: 'numeric' })}</span></div>
            {list.length ? list.map((e: CalEvent) => (
              <div key={e.id} className={`cal-ev${e.end < now ? ' past' : ''}`}>
                <span className="mono">{e.start.slice(11, 16)}</span>
                <b title={e.notes || undefined}>{e.title}</b>
                <button className="job-x" aria-label={`Delete ${e.title}`} onClick={() => { act('event_remove', { id: e.id }); sound.play('cancel'); }}><Icon.x width={10} height={10} /></button>
              </div>
            )) : <div className="cal-empty">—</div>}
          </div>
        );
      })}
      <div className="empty-note">Ask Jarvis: “add dentist Friday at 3pm, remind me 30 minutes before”.</div>
    </div>
  );
}

/* ───── Reminder pop-ups ───── */
export function Alerts({ items, onDismiss }: { items: Alert[]; onDismiss: (id: string) => void }) {
  if (!items.length) return null;
  return (
    <div className="alerts" role="region" aria-label="Reminders" aria-live="assertive">
      {items.map((a) => (
        <div key={a.id} className="alert glass">
          <Icon.clock width={16} height={16} style={{ color: 'var(--accent)', flex: 'none' }} />
          <div><b>{a.title}</b><span>{a.text}</span></div>
          <button className="job-x" aria-label="Dismiss" onClick={() => onDismiss(a.id)}><Icon.x width={12} height={12} /></button>
        </div>
      ))}
    </div>
  );
}

/* ───── Home PC: the always-on worker at home ───── */
export function PcWin({ ws, act }: { ws: Workspace; act: Act }) {
  const pc = ws.pc;
  const jobs = (ws.jobs ?? []).filter((j) => j.kind === 'pc');
  const state = !pc?.linked ? 'not linked' : !pc.connected ? 'unreachable' : pc.online ? 'online' : 'offline';
  const info = pc?.info;
  return (
    <div>
      <div className="pc-head">
        <span className={`live-dot${state === 'online' ? '' : ' off'}`} />
        <b>{info?.host ?? 'Home PC'}</b>
        <span className="mono pc-state">{state}</span>
      </div>
      {state === 'not linked' && <div className="empty-note">No PC linked yet. Follow SETUP-PC.md to set up the home PC, then restart Jarvis.</div>}
      {state === 'unreachable' && <div className="empty-note">Can’t reach the job board. Is Tailscale on, and the PC awake?</div>}
      {state === 'offline' && <div className="empty-note">The PC isn’t running the worker. Jobs you send will wait and run when it’s back.</div>}
      {info && state === 'online' && (
        <>
          <div className="pc-os mono">{info.os}{info.telegram ? ' · Telegram on' : ''}</div>
          {[['CPU', info.cpu], ['Memory', info.ram]].map(([l, v]) => (
            <div className="pc-bar" key={l as string}><span>{l}</span><div className="bar"><i style={{ width: `${v}%` }} /></div><span className="mono">{v}%</span></div>
          ))}
        </>
      )}
      <div className="subhead" style={{ marginTop: 10 }}><span>Recent jobs</span><span>{jobs.filter((j) => j.status === 'running').length} running</span></div>
      {jobs.length ? jobs.map((j) => <JobRow key={j.id} j={j} act={act} />) : <div className="empty-note">Try “have the PC open Spotify” or “ask the PC how much disk space is left”.</div>}
    </div>
  );
}
