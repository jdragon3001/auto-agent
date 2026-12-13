import { useEffect, useMemo, useRef, useState } from 'react';
import { AppState } from 'react-native';

import { useApi } from '../../data/api';
import type { ConvState, Line } from '../../data/types';

const merge = (a: Line[], b: Line[]) => {
  const byId = new Map<number, Line>();
  for (const l of a) byId.set(l.id, l);
  for (const l of b) byId.set(l.id, l);
  return [...byId.values()].sort((x, y) => x.ts - y.ts || x.id - y.id);
};

/**
 * The transcript of a conversation. While it is open (or closing), new lines are fetched every 3 s
 * after the last one we hold and merged in time order. When the hub says the state moved on
 * (closed, notes queued), `onState` fires so the detail reloads.
 */
export function useLiveLines(id: number, base: Line[], state: ConvState, onState: () => void) {
  const api = useApi();
  const [extra, setExtra] = useState<Line[]>([]);
  // the detail wins: it knows who said a line once the voices have been told apart
  const lines = useMemo(() => merge(extra, base), [base, extra]);
  const last = useRef(0);
  const seen = useRef(state);
  const cb = useRef(onState);
  const live = state === 'open' || state === 'closing';
  useEffect(() => { seen.current = state; }, [state]);
  useEffect(() => {
    cb.current = onState;
    last.current = lines.reduce((m, l) => Math.max(m, l.id), 0);
  });
  useEffect(() => {
    if (!api || !live) return;
    let on = true;
    let busy = false;
    const tick = async () => {
      if (busy || (typeof document !== 'undefined' && document.hidden) || AppState.currentState !== 'active') return;
      busy = true;
      try {
        const r = await api.lines(id, last.current);
        if (!on) return;
        if (r.lines.length) setExtra((l) => merge(l, r.lines));
        if (r.state !== seen.current) { seen.current = r.state; cb.current(); }
      } catch {
        // The next tick retries.
      } finally {
        busy = false;
      }
    };
    tick();
    const t = setInterval(tick, 3000);
    return () => { on = false; clearInterval(t); };
  }, [api, id, live]);
  return { lines, live };
}
