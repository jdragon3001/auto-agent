const d = (ts: number) => new Date(ts * 1000);
/** A space before AM or PM that never breaks across lines. */
const glue = (s: string) => s.replace(/\s+(AM|PM)/i, '\u00a0$1');
export const clock = (ts: number) => glue(d(ts).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }));
export const stamp = (ts: number | null) =>
  ts ? glue(d(ts).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })) : '';
export const minutes = (a: number, b: number) => Math.max(1, Math.round((b - a) / 60));
const BRANDS: [RegExp, string][] = [[/\bimessage\b/gi, 'iMessage'], [/\bgithub\b/gi, 'GitHub']];
export const kindName = (s: string | null | undefined) =>
  BRANDS.reduce((t, [re, to]) => t.replace(re, to), (s || '').replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase()));

/** 'Short term', 'Low effort': how an idea is sized. */
export const ideaTags = (d: { horizon?: string | null; effort?: string | null } | null | undefined) =>
  [d?.horizon && kindName(d.horizon), d?.effort && `${d.effort[0].toUpperCase()}${d.effort.slice(1)} effort`]
    .filter((t): t is string => !!t);

export function dayName(ts: number) {
  const day = d(ts);
  const today = new Date();
  const y = new Date(); y.setDate(today.getDate() - 1);
  if (day.toDateString() === today.toDateString()) return 'Today';
  if (day.toDateString() === y.toDateString()) return 'Yesterday';
  return day.toLocaleDateString([], { weekday: 'long', month: 'short', day: 'numeric' });
}

export function ago(ts: number | null) {
  if (!ts) return '';
  const h = (Date.now() / 1000 - ts) / 3600;
  return h < 1 ? `${Math.max(1, Math.round(h * 60))} min` : h < 48 ? `${Math.round(h)} h` : `${Math.round(h / 24)} days`;
}

export function secondsAgo(s: number) {
  return glueNum(s < 90 ? `${s} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 172800 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`);
}
const glueNum = (t: string) => t.replace(/(\d) /, '$1\u00a0');

export const plural = (n: number, one: string, many = one + 's') => `${n.toLocaleString()}\u00a0${n === 1 ? one : many}`;

const pad = (n: number) => String(n).padStart(2, '0');
/** A local calendar date as YYYY-MM-DD, the form the hub uses for due dates. */
export const isoDay = (x: Date = new Date()) => `${x.getFullYear()}-${pad(x.getMonth() + 1)}-${pad(x.getDate())}`;
export const isoDate = (s: string) => /^\d{4}-\d{2}-\d{2}$/.test(s) && !Number.isNaN(Date.parse(`${s}T00:00:00`));
/** "Dec 17" for a YYYY-MM-DD due date. */
export const dueLabel = (s: string) => new Date(`${s}T00:00:00`).toLocaleDateString([], { month: 'short', day: 'numeric' });
export const addDays = (n: number) => { const x = new Date(); x.setDate(x.getDate() + n); return isoDay(x); };
