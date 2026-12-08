const d = (ts: number) => new Date(ts * 1000);
export const clock = (ts: number) => d(ts).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
export const stamp = (ts: number | null) =>
  ts ? d(ts).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '';
export const minutes = (a: number, b: number) => Math.max(1, Math.round((b - a) / 60));
export const kindName = (s: string | null | undefined) => (s || '').replaceAll('_', ' ');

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
  return s < 90 ? `${s} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 172800 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} days ago`;
}

export const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`;
