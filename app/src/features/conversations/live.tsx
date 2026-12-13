import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { AppState } from 'react-native';

import { useApi } from '../../data/api';
import type { LiveItem } from '../../data/types';
import { LiveRow } from '../../ui';

export type LiveConv = LiveItem & { at: number };

/** The spoken conversations being listened to ("live") or written up ("notes"), refreshed every 3 s while the app is in front. */
export function useLive(): LiveConv[] {
  const api = useApi();
  const [items, setItems] = useState<LiveConv[]>([]);
  useEffect(() => {
    if (!api) return;
    let on = true;
    const load = () => {
      if ((typeof document !== 'undefined' && document.hidden) || AppState.currentState !== 'active') return;
      api.live().then((r) => on && setItems(r.live.map((x) => ({ ...x, at: Date.now() })))).catch(() => {
        // Keep the last answer; the next poll retries.
      });
    };
    load();
    const id = setInterval(load, 3000);
    return () => { on = false; clearInterval(id); };
  }, [api]);
  return items;
}

/** Seconds the conversation has run, counted from the hub's last answer so a skewed clock can't distort it. */
export function useLength(c: LiveConv | undefined) {
  const [now, setNow] = useState(() => Date.now());
  const running = !!c;
  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [running]);
  return c ? c.length_s + Math.max(0, now - c.at) / 1000 : 0;
}

export function clockLength(s: number) {
  const m = Math.floor(s / 60);
  return `${m}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
}

/** The pinned Live row (sidebar, above the tab bar): "Live: <title or Listening…>", or "Writing notes" once it closed. One tap opens it. */
export function LiveBar() {
  const items = useLive();
  const c = items.find((x) => x.state === 'live') ?? items[0];
  const len = useLength(c);
  if (!c) return null;
  const go = () => router.navigate(`/conversations?id=${c.id}` as never);
  return c.state === 'live'
    ? <LiveRow title={c.title || 'Listening…'} detail={clockLength(len)} onPress={go} />
    : <LiveRow label="Writing notes" tone="warn" title={c.title || ''} onPress={go} />;
}

/** Ticking "Live · 7:12" tag for a list row. */
export function LiveLength({ c }: { c: LiveConv }) {
  const len = useLength(c);
  return <>{c.state === 'live' ? `Live · ${clockLength(len)}` : 'Writing notes'}</>;
}
