import { useEffect, useRef, useState } from 'react';
import { Icon } from './Icons';
import { Orb } from './Orb';
import { DotMatrix } from '../lib/DotMatrix';
import { sound } from '../lib/sound';
import { Markdown, openExternal } from '../lib/Markdown';
import type { CoreState, Jarvis, LogItem, Stats, Win, Workspace } from '../lib/useJarvis';

const pad2 = (n: number) => String(n).padStart(2, '0');
type Act = Jarvis['act'];


function AddRow({ placeholder, onAdd }: { placeholder: string; onAdd: (t: string) => void }) {
  const [v, setV] = useState('');
  return (
    <form className="add-row" onSubmit={(e) => { e.preventDefault(); if (v.trim()) { onAdd(v.trim()); setV(''); } }}>
      <Icon.plus />
      <input value={v} onChange={(e) => setV(e.target.value)} placeholder={placeholder} />
    </form>
  );
}

function Check({ on, onClick, label }: { on: boolean; onClick: () => void; label: string }) {
  return (
    <button className={`check${on ? ' on' : ''}`} role="checkbox" aria-checked={on} aria-label={label}
      onClick={() => { if (!on) sound.play('check'); onClick(); }}>
      {on && <Icon.check />}
    </button>
  );
}

/* ───── Core ───── */
const STATE_LABEL: Record<CoreState, [string, string]> = {
  offline: ['Offline', 'Core unreachable · retrying'],
  idle: ['Idle', '“Hey Jarvis” · ⌘J'],
  listening: ['Listening', 'go ahead · Esc to cancel'],
  thinking: ['Thinking', 'planning'],
  speaking: ['Responding', 'streaming'],
};
export function CoreWin({ state, theme, level }: { state: CoreState; theme: string; level?: { current: number } }) {
  const [label, hint] = STATE_LABEL[state];
  return (
    <div className="core-win">
      <div className="orb-wrap"><Orb state={state} theme={theme} level={level} /></div>
      <div className="info"><span className="state">{label}</span><span className="hint mono">{hint}</span></div>
    </div>
  );
}

/* ───── System ───── */
export function SystemWin({ stats, firstTokenMs }: { stats: Stats | null; firstTokenMs: number | null }) {
  const tps = Math.round(stats?.tps ?? 0);
  return (
    <div className="sys">
      <div className="big"><DotMatrix value={pad2(tps)} dot={4.4} gap={2} /><span className="unit">tok/s · last reply</span></div>
      <div className="meter mono"><span>CPU</span><div className="bar"><i style={{ width: `${stats?.cpu ?? 0}%` }} /></div><span>{stats?.cpu ?? '--'}%</span></div>
      <div className="meter mono"><span>RAM</span><div className="bar"><i style={{ width: `${stats?.ram ?? 0}%` }} /></div><span>{stats?.ram ?? '--'}%</span></div>
      <dl className="kv mono">
        <dt>Model</dt><dd>{stats?.model ?? '—'}</dd>
        <dt>Engine</dt><dd>{stats ? (stats.ollama ? (stats.model_loaded ? 'warm' : 'cold') : 'Ollama off') : '—'}</dd>
        <dt>First token</dt><dd>{firstTokenMs != null ? `${firstTokenMs} ms` : '—'}</dd>
        <dt>Memory</dt><dd>{stats ? `${stats.ram_used_gb} GB` : '—'}</dd>
      </dl>
    </div>
  );
}

/* ───── Activity ───── */
export function ActivityWin({ items }: { items: LogItem[] }) {
  if (!items.length) return <div className="empty-note">Nothing yet. What Jarvis does shows up here.</div>;
  return (
    <ul className="list feed">
      {items.map((l) => (
        <li key={l.id}>
          <span className="t mono">{pad2(l.time.getHours())}:{pad2(l.time.getMinutes())}</span>
          <span className={`d ${l.tone ?? ''}`} />
          <span className="txt" title={l.text}>{l.text}<span className="tag mono">{l.tag}</span></span>
        </li>
      ))}
    </ul>
  );
}

/* ───── To-do ───── */
export function TodoWin({ ws, act }: { ws: Workspace; act: Act }) {
  const open = ws.todos.filter((t) => !t.done), done = ws.todos.filter((t) => t.done);
  return (
    <div>
      <div className="subhead"><span>{open.length} open</span>{done.length > 0 && <button className="pill" onClick={() => act('todo_clear_done')}>Clear done</button>}</div>
      {!ws.todos.length && <div className="empty-note">No to-dos. Add one below, or say “add … to my to-dos”.</div>}
      <ul className="list">
        {[...open, ...done].map((t) => (
          <li key={t.id} className={t.done ? 'done' : ''}>
            <Check on={t.done} label={t.text} onClick={() => act('todo_toggle', { id: t.id })} />
            <span className="txt">{t.text}</span>
            <button className="del" aria-label={`Delete ${t.text}`} onClick={() => act('todo_remove', { id: t.id })}><Icon.x /></button>
          </li>
        ))}
      </ul>
      <AddRow placeholder="Add a to-do" onAdd={(text) => act('todo_add', { text })} />
    </div>
  );
}

/* ───── Notes ───── */
export function NotesWin({ win, ws, act }: { win: Win; ws: Workspace; act: Act }) {
  const note = ws.notes.find((n) => n.id === win.props.note_id);
  const [title, setTitle] = useState(note?.title ?? '');
  const [body, setBody] = useState(note?.content ?? '');
  const editing = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // Notes open formatted; click Edit (or an empty note) to change them.
  const [mode, setMode] = useState<'view' | 'edit'>('view');
  useEffect(() => setMode(note && note.content.trim() ? 'view' : 'edit'), [note?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Take updates from Jarvis unless you're mid-edit.
  useEffect(() => {
    if (!editing.current && note) { setTitle(note.title); setBody(note.content); }
  }, [note?.title, note?.content]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!note) {
    return (
      <div className="notes-pick">
        <button className="pill" onClick={() => act('note_new', { window: win.id })}><Icon.plus width={12} height={12} />New note</button>
        <div className="subhead" style={{ marginTop: 12 }}><span>All notes</span></div>
        {!ws.notes.length && <div className="empty-note">No notes yet. Try “Jarvis, note that…”.</div>}
        {[...ws.notes].sort((a, b) => b.updated - a.updated).map((n) => (
          <button key={n.id} className="item" onClick={() => act('note_select', { window: win.id, note_id: n.id })}>
            {n.title || 'Untitled'}<small>{n.content.slice(0, 80) || 'Empty'}</small>
          </button>
        ))}
      </div>
    );
  }

  const save = (t: string, c: string) => {
    editing.current = true;
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      act('note_edit', { id: note.id, title: t, content: c });
      editing.current = false;
    }, 500);
  };
  return (
    <div className="note">
      <input value={title} placeholder="Title" onChange={(e) => { setTitle(e.target.value); save(e.target.value, body); }} />
      {mode === 'edit'
        ? <textarea value={body} placeholder="Write something…" autoFocus={!body} onChange={(e) => { setBody(e.target.value); save(title, e.target.value); }} />
        : <div className="note-body" onDoubleClick={() => setMode('edit')}><Markdown text={body} /></div>}
      <div className="foot mono">
        <button className="pill" onClick={() => act('note_select', { window: win.id, note_id: null })}>All notes</button>
        <button className="pill" onClick={() => setMode(mode === 'edit' ? 'view' : 'edit')}>{mode === 'edit' ? 'Done' : 'Edit'}</button>
        <span>edited {new Date(note.updated * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
      </div>
    </div>
  );
}

/* ───── News ───── */
const SOURCES: [string, string][] = [['world', 'World'], ['tech', 'Tech'], ['science', 'Science'], ['hn', 'Hacker News']];
export function NewsWin({ win, ws, act }: { win: Win; ws: Workspace; act: Act }) {
  const [src, setSrc] = useState<string>(win.props.source ?? 'world');
  const feed = ws.news?.[src];
  useEffect(() => { if (!feed) act('news_refresh', { source: src }); }, [src]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div>
      <div className="news-tabs">
        {SOURCES.map(([k, l]) => <button key={k} className={src === k ? 'on' : ''} onClick={() => { setSrc(k); sound.play('click'); }}>{l}</button>)}
        <button aria-label="Refresh" onClick={() => { act('news_refresh', { source: src }); sound.play('click'); }} style={{ marginLeft: 'auto' }}><Icon.refresh width={12} height={12} /></button>
      </div>
      {feed?.error && <div className="empty-note">{feed.error}</div>}
      {!feed && <div className="empty-note">Fetching headlines…</div>}
      {feed?.items.map((it, i) => (
        <button key={it.url + i} className="news-item" style={{ animationDelay: `${i * 30}ms` }} onClick={() => openExternal(it.url)}>
          <b>{it.title}</b>
          {it.summary && <small>{it.summary.replace(/<[^>]+>/g, '')}</small>}
        </button>
      ))}
      {feed && <div className="empty-note mono">updated {new Date(feed.fetched * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</div>}
    </div>
  );
}

/* ───── Projects ───── */
export function ProjectsWin({ ws, act }: { ws: Workspace; act: Act }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <div>
      {!ws.projects.length && <div className="empty-note">No projects yet.</div>}
      {ws.projects.map((p) => {
        const done = p.tasks.filter((t) => t.done).length;
        return (
          <div className="proj" key={p.id}>
            <div className="proj-head" onClick={() => { setOpen(open === p.id ? null : p.id); sound.play('click'); }}>
              <Icon.folder width={14} height={14} style={{ color: 'var(--muted)' }} />
              <b>{p.name}</b>
              <span className="n mono">{done}/{p.tasks.length}</span>
            </div>
            <div className={`bar${done === p.tasks.length && p.tasks.length ? ' lime' : ''}`}><i style={{ width: `${p.tasks.length ? (done / p.tasks.length) * 100 : 0}%` }} /></div>
            {open === p.id && (
              <>
                <ul className="list" style={{ marginTop: 6 }}>
                  {p.tasks.map((t) => (
                    <li key={t.id} className={t.done ? 'done' : ''}>
                      <Check on={t.done} label={t.text} onClick={() => act('task_toggle', { id: t.id })} />
                      <span className="txt">{t.text}</span>
                      {t.due && <span className="chip mono">{t.due}</span>}
                    </li>
                  ))}
                </ul>
                <AddRow placeholder={`Add a task to ${p.name}`} onAdd={(text) => act('task_add', { project: p.id, text })} />
              </>
            )}
          </div>
        );
      })}
      <AddRow placeholder="New project" onAdd={(name) => act('project_add', { name })} />
    </div>
  );
}

/* ───── Tasks (all projects) ───── */
export function TasksWin({ ws, act }: { ws: Workspace; act: Act }) {
  const groups = ws.projects.filter((p) => p.tasks.length);
  if (!groups.length) return <div className="empty-note">No tasks. Ask Jarvis to add tasks to a project.</div>;
  return (
    <div>
      {groups.map((p) => (
        <div key={p.id}>
          <div className="subhead"><span>{p.name}</span><span>{p.tasks.filter((t) => !t.done).length} left</span></div>
          <ul className="list">
            {[...p.tasks].sort((a, b) => +a.done - +b.done).map((t) => (
              <li key={t.id} className={t.done ? 'done' : ''}>
                <Check on={t.done} label={t.text} onClick={() => act('task_toggle', { id: t.id })} />
                <span className="txt">{t.text}</span>
                {t.due && <span className="chip mono">{t.due}</span>}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

/* ───── Timer ───── */
const fired = new Set<string>();
export function TimerWin({ win, act }: { win: Win; act: Act }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 250); return () => clearInterval(t); }, []);
  const ends = Number(win.props.ends_at), total = Number(win.props.duration_s) * 1000;
  const left = Math.max(0, ends - now);
  const done = left === 0;
  useEffect(() => {
    // Ring once when it finishes (but not for timers that ended while the app was closed).
    if (done && !fired.has(win.id)) {
      fired.add(win.id);
      if (now - ends < 3000) sound.play('timerDone');
    }
  }, [done]); // eslint-disable-line react-hooks/exhaustive-deps
  const s = Math.ceil(left / 1000);
  const text = s >= 3600 ? `${Math.floor(s / 3600)}:${pad2(Math.floor((s % 3600) / 60))}` : `${pad2(Math.floor(s / 60))}:${pad2(s % 60)}`;
  return (
    <div className={`timer${done ? ' done' : ''}`}>
      <DotMatrix value={text} dot={4.6} gap={2} />
      <div className="bar lime" style={{ width: '70%' }}><i style={{ width: `${total ? (1 - left / total) * 100 : 100}%` }} /></div>
      <div className="row">
        <button className="pill" onClick={() => act('timer_extend', { id: win.id, seconds: 60 })}>+1 min</button>
        <button className="pill" onClick={() => act('close', { id: win.id })}>{done ? 'Dismiss' : 'Cancel'}</button>
      </div>
    </div>
  );
}

/* ───── Clock ───── */
export function ClockWin() {
  const [now, setNow] = useState(new Date());
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 1000); return () => clearInterval(t); }, []);
  return (
    <div className="clock">
      <DotMatrix value={`${pad2(now.getHours())}:${pad2(now.getMinutes())}`} dot={5} gap={2.2} />
      <div className="bar" style={{ width: '60%' }}><i style={{ width: `${(now.getSeconds() / 59) * 100}%` }} /></div>
      <span className="date mono">{now.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' })}</span>
    </div>
  );
}
