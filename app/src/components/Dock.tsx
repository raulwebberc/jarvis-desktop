import { Markdown } from '../lib/Markdown';
import { useEffect, useRef, useState } from 'react';
import { Icon } from './Icons';
import { sound } from '../lib/sound';
import type { CoreState, Msg } from '../lib/useJarvis';

export function Dock({
  state, messages, onSend, onStop, onReset, onMic,
}: {
  state: CoreState;
  messages: Msg[];
  onSend: (t: string) => boolean;
  onStop: () => void;
  onReset: () => void;
  onMic: () => void;
}) {
  const [text, setText] = useState('');
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const busy = state === 'thinking' || state === 'speaking';
  const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant');

  // Open the conversation panel whenever a message is added.
  const count = messages.length;
  useEffect(() => {
    if (count > 0) setOpen(true);
  }, [count]);

  useEffect(() => {
    if (open) sound.play('open');
  }, [open]);

  // Keep the newest text in view while streaming.
  useEffect(() => {
    const el = list.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  // ⌘K focuses the prompt, Esc closes the panel.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); input.current?.focus(); }
      if (e.key === 'Escape' && open) { setOpen(false); sound.play('close'); }
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [open]);

  const submit = () => {
    if (busy) { onStop(); return; }
    if (onSend(text)) {
      setText('');
      if (input.current) input.current.style.height = 'auto';
    } else if (state === 'offline') {
      sound.play('error');
    }
  };

  return (
    <div className="dock">
      {open && messages.length > 0 && (
        <section className="sheet glass" aria-live="polite">
          <div className="sheet-head">
            <span className="mono">jarvis · {lastAssistant?.stats?.tps ? `${lastAssistant.stats.tps} tok/s` : 'local'}</span>
            <span className="grow" />
            <button className="pill" onClick={() => { onReset(); setOpen(false); sound.play('close'); }}><Icon.trash width={12} height={12} />New chat</button>
            <button className="icon-btn" style={{ width: 28, height: 28 }} aria-label="Hide conversation" onClick={() => { setOpen(false); sound.play('close'); }}>
              <Icon.x width={12} height={12} />
            </button>
          </div>
          <div className="msgs" ref={list}>
            {messages.map((m) => (
              <div key={m.id} className={`msg ${m.role}`}>
                {!!m.tools?.length && (
                  <div className="steps">
                    {m.tools.map((t, i) => (
                      <span key={i} className={`step mono ${t.status}`} title={t.result}><i className="sp" />{t.name.replace(/_/g, ' ')}</span>
                    ))}
                  </div>
                )}
                {m.role === 'assistant' ? <Markdown text={m.text.trim()} /> : m.text.trim()}
                {m.streaming && (m.text.trim() ? <span className="caret" /> : !m.tools?.some((t) => t.status === 'running') && <span className="typing"><i /><i /><i /></span>)}
                {m.role === 'assistant' && m.stats && !m.streaming && (
                  <span className="meta mono">
                    {m.stats.cancelled ? 'interrupted' : `${m.tools?.length ? `${m.tools.length} action${m.tools.length > 1 ? 's' : ''} · ` : ''}${m.stats.tps} tok/s · ${((m.stats.total_ms ?? 0) / 1000).toFixed(1)} s`}
                  </span>
                )}
              </div>
            ))}
            {state === 'thinking' && messages[messages.length - 1]?.role === 'user' && ( // waiting for the first event
              <div className="typing" aria-label="Jarvis is thinking"><i /><i /><i /></div>
            )}
          </div>
        </section>
      )}
      <div className={`prompt glass${busy ? ' busy' : ''}`}>
        <textarea
          ref={input}
          rows={1}
          value={text}
          placeholder={state === 'offline' ? 'Jarvis Core is offline…' : state === 'listening' ? 'Listening… (Esc to cancel)' : 'Ask Jarvis anything, or say “Hey Jarvis”…'}
          onChange={(e) => {
            setText(e.target.value);
            e.target.style.height = 'auto';
            e.target.style.height = `${e.target.scrollHeight}px`;
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); }
          }}
          onFocus={() => { if (messages.length && !open) setOpen(true); }}
        />
        <div className="prompt-row">
          <button className="mode" onClick={() => { setOpen((o) => !o); sound.play('toggle'); }} disabled={!messages.length}>
            <Icon.chat /><span className="lbl">{open ? 'Hide chat' : 'Show chat'}</span>
          </button>
          <span className="grow" />
          <span className="mono" style={{ fontSize: 11, color: 'var(--muted)', marginRight: 6 }}>⌘K type · ⌘J talk</span>
          <button className={`icon-btn mic${state === 'listening' ? ' on' : ''}`} aria-label="Voice" onClick={onMic}><Icon.mic /></button>
          <button className={`send${busy ? ' stop' : ''}`} aria-label={busy ? 'Stop' : 'Send'} onClick={submit}>
            {busy ? <Icon.stop /> : <Icon.arrow />}
          </button>
        </div>
        <div className="spectrum" />
      </div>
    </div>
  );
}
