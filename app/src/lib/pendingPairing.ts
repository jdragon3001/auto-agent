import { useSyncExternalStore } from 'react';

import { HubConfig } from './config';

// Module-level store: survives root-layout remounts that happen when a link opens the app.
let pending: HubConfig | null = null;
const listeners = new Set<() => void>();

export function setPendingPairing(c: HubConfig | null) {
  pending = c;
  listeners.forEach((l) => l());
}

export function usePendingPairing(): HubConfig | null {
  return useSyncExternalStore(
    (l) => { listeners.add(l); return () => listeners.delete(l); },
    () => pending,
    () => pending,
  );
}
