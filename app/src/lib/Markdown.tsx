import type { ReactNode } from 'react';

/** Open a web link in the default browser (Mac app) or a new tab. http(s) only. */
export async function openExternal(url: string) {
  if (!/^https?:\/\//i.test(url)) return;
  try {
    const { openUrl } = await import('@tauri-apps/plugin-opener');
    await openUrl(url);
  } catch {
    window.open(url, '_blank', 'noopener');
  }
}

const INLINE = /(\*\*[^*\n]+\*\*|__[^_\n]+__|`[^`\n]+`|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s)<>]+|\*[^*\s][^*\n]*\*|_[^_\s][^_\n]*_)/g;

function link(href: string, label: ReactNode, key: number) {
  return <a key={key} href={href} onClick={(e) => { e.preventDefault(); void openExternal(href); }}>{label}</a>;
}

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0, k = 0;
  for (const m of text.matchAll(INLINE)) {
    const t = m[0], i = m.index ?? 0;
    if (i > last) out.push(text.slice(last, i));
    if (t.startsWith('**') || t.startsWith('__')) out.push(<b key={k++}>{inline(t.slice(2, -2))}</b>);
    else if (t.startsWith('`')) out.push(<code key={k++}>{t.slice(1, -1)}</code>);
    else if (t.startsWith('[')) { const mm = /^\[([^\]]+)\]\((.+)\)$/.exec(t)!; out.push(link(mm[2], mm[1], k++)); }
    else if (t.startsWith('http')) out.push(link(t, t.replace(/^https?:\/\/(www\.)?/, '').slice(0, 48), k++));
    else out.push(<i key={k++}>{inline(t.slice(1, -1))}</i>);
    last = i + t.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** A small, safe Markdown renderer (no raw HTML): headings, lists, bold, italics, code, links. */
export function Markdown({ text, className = 'md' }: { text: string; className?: string }) {
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  let para: string[] = [];
  const flushPara = () => { if (para.length) blocks.push(<p key={blocks.length}>{inline(para.join(' '))}</p>); para = []; };
  const flushList = () => {
    if (!list) return;
    const items = list.items.map((it, i) => <li key={i}>{inline(it)}</li>);
    blocks.push(list.ordered ? <ol key={blocks.length}>{items}</ol> : <ul key={blocks.length}>{items}</ul>);
    list = null;
  };
  for (const raw of text.split('\n')) {
    const line = raw.trimEnd();
    const h = /^(#{1,4})\s+(.*)$/.exec(line);
    const ul = /^\s*[-*•]\s+(.*)$/.exec(line);
    const ol = /^\s*\d+[.)]\s+(.*)$/.exec(line);
    if (!line.trim()) { flushPara(); flushList(); }
    else if (h) { flushPara(); flushList(); blocks.push(<h4 key={blocks.length}>{inline(h[2])}</h4>); }
    else if (ul || ol) {
      flushPara();
      const ordered = !!ol;
      if (!list || list.ordered !== ordered) { flushList(); list = { ordered, items: [] }; }
      list.items.push((ul ?? ol)![1]);
    } else { flushList(); para.push(line.trim()); }
  }
  flushPara(); flushList();
  return <div className={className}>{blocks}</div>;
}
