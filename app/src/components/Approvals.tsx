import { useEffect, useState } from 'react';
import { Icon } from './Icons';
import type { Approval } from '../lib/useJarvis';

const SOURCE: Record<string, string> = { jarvis: 'Jarvis', pc: 'Home PC', telegram: 'Telegram', claude: 'Claude' };

/** Approve / Deny cards for risky actions. Nothing runs until you choose. */
export function Approvals({ items, onAnswer }: { items: Approval[]; onAnswer: (id: string, ok: boolean) => void }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!items.length) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [items.length]);

  // Esc denies the newest request; ⌘↩ approves it (deliberately not plain Enter).
  useEffect(() => {
    const top = items[items.length - 1];
    if (!top) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.preventDefault(); onAnswer(top.id, false); }
      if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); onAnswer(top.id, true); }
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [items, onAnswer]);

  if (!items.length) return null;
  return (
    <div className="approvals" role="region" aria-label="Waiting for your approval">
      {items.map((a) => {
        const left = Math.max(0, Math.round(a.expires - now / 1000));
        return (
          <div key={a.id} className="approval glass" role="alertdialog" aria-labelledby={`ap-${a.id}`}>
            <div className="ap-head">
              <Icon.spark width={14} height={14} />
              <b id={`ap-${a.id}`}>{a.title}</b>
              <span className="ap-src mono">{SOURCE[a.source] ?? a.source} · {left}s</span>
            </div>
            <pre className="ap-detail mono">{a.detail}</pre>
            <div className="ap-actions">
              <button className="ap-btn" onClick={() => onAnswer(a.id, false)}>Deny <kbd>esc</kbd></button>
              <button className="ap-btn ok" onClick={() => onAnswer(a.id, true)}>Approve <kbd>⌘↩</kbd></button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
