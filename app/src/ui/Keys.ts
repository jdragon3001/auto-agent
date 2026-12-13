import { useEffect, useRef } from 'react';
import { Platform } from 'react-native';

const typing = (e: KeyboardEvent) => {
  const el = e.target as HTMLElement | null;
  return !!el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable);
};

/** j / k (or the arrow keys) move through a list on a desktop browser. Ignored while typing or when a modifier is held. */
export function useListKeys<K extends string | number>(ids: K[], current: K | null, onMove: (id: K) => void, enabled = true) {
  const live = useRef({ ids, current, onMove });
  useEffect(() => { live.current = { ids, current, onMove }; });
  useEffect(() => {
    if (Platform.OS !== 'web' || !enabled) return;
    const on = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || typing(e)) return;
      const step = e.key === 'j' || e.key === 'ArrowDown' ? 1 : e.key === 'k' || e.key === 'ArrowUp' ? -1 : 0;
      const { ids: list, current: cur, onMove: move } = live.current;
      if (!step || !list.length) return;
      e.preventDefault();
      const i = cur === null ? -1 : list.indexOf(cur);
      move(list[Math.min(list.length - 1, Math.max(0, i + step))]);
    };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  }, [enabled]);
}

/** ⌘K or Ctrl+K, on the web. */
export function useCommandKey(onKey: () => void) {
  const fn = useRef(onKey);
  useEffect(() => { fn.current = onKey; });
  useEffect(() => {
    if (Platform.OS !== 'web') return;
    const on = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); fn.current(); }
    };
    window.addEventListener('keydown', on);
    return () => window.removeEventListener('keydown', on);
  }, []);
}
