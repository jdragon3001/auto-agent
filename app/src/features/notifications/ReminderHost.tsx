import { useEffect } from 'react';
import { AppState } from 'react-native';

import { useApi } from '../../data/api';
import { remindersSupported, syncReminders } from './reminders';

/** Mounted once under the hub: keeps the iPhone's reminders in line with the hub on open, on return to the app, and every minute. Nothing on web. */
export function ReminderHost() {
  const api = useApi();
  useEffect(() => {
    if (!remindersSupported || !api) return;
    void syncReminders(api);
    const timer = setInterval(() => void syncReminders(api), 60000);
    const sub = AppState.addEventListener('change', (s) => { if (s === 'active') void syncReminders(api); });
    return () => { clearInterval(timer); sub.remove(); };
  }, [api]);
  return null;
}
