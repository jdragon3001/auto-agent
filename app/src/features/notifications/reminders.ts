import * as Notifications from 'expo-notifications';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

import type { Api } from '../../data/api';
import { dueLabel, isoDay } from '../../data/format';
import type { Task } from '../../data/types';

/**
 * Local reminders for due dates, iPhone only. After each sync the hub's due list is compared
 * with what is scheduled: anything missing is scheduled for 09:00 on its due date, anything
 * changed or finished is cancelled. A task keeps one notification, named by its id.
 */
const KEY = 'aa.reminders.off';
const PREFIX = 'aa-task-';
const LIMIT = 60; // iOS keeps at most 64 pending local notifications.
export const remindersSupported = Platform.OS === 'ios';

// Show a reminder as a banner even while the app is open.
if (remindersSupported) {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({ shouldShowBanner: true, shouldShowList: true, shouldPlaySound: false, shouldSetBadge: false }),
  });
}

let api: Api | null = null;
let running = false;
let again = false;

export async function remindersOn(): Promise<boolean> {
  if (!remindersSupported) return false;
  return (await SecureStore.getItemAsync(KEY).catch(() => null)) !== '1';
}

export async function setRemindersOn(on: boolean): Promise<void> {
  if (!remindersSupported) return;
  await SecureStore.setItemAsync(KEY, on ? '0' : '1');
  await syncReminders();
}

/** Asks once: only while the phone has never been asked. Returns whether alerts are allowed. */
export async function ensurePermission(): Promise<boolean> {
  const cur = await Notifications.getPermissionsAsync();
  if (cur.granted) return true;
  if (!cur.canAskAgain) return false;
  return (await Notifications.requestPermissionsAsync({ ios: { allowAlert: true, allowSound: true } })).granted;
}

const title = (t: Task) => `${t.action === 'follow_up' ? 'Follow up' : 'Due'}: ${t.action_summary || t.title || 'Untitled action'}`.slice(0, 120);

type Want = { id: string; at: Date; title: string; body: string; sig: string };

/** What should be pending: one entry per open task with a due date whose 09:00 is still ahead. */
export function wanted(tasks: Task[], now = new Date()): Map<string, Want> {
  const out = new Map<string, Want>();
  for (const t of tasks) {
    if (!t.due || t.status !== 'open') continue;
    const at = new Date(`${t.due}T09:00:00`);
    if (at <= now) continue;
    const id = `${PREFIX}${t.id}`;
    out.set(id, { id, at, title: title(t), body: `Due ${dueLabel(t.due)}${t.area ? ` · ${t.area}` : ''}`, sig: `${t.due}|${title(t)}` });
  }
  return out;
}

const sigOf = (n: Notifications.NotificationRequest) => (n.content.data as { sig?: string } | undefined)?.sig;

/** Bring the phone's pending notifications in line with the hub. A call during a run queues one more run. */
export async function syncReminders(withApi?: Api | null): Promise<void> {
  if (!remindersSupported) return;
  if (withApi) api = withApi;
  if (!api) return;
  if (running) { again = true; return; }
  running = true;
  try {
    const mine = (await Notifications.getAllScheduledNotificationsAsync()).filter((n) => n.identifier.startsWith(PREFIX));
    let want = new Map<string, Want>();
    if (await remindersOn()) {
      const today = isoDay();
      const [due, upcoming] = await Promise.all([api.due(today), api.upcoming(today, 60)]);
      if (await ensurePermission()) want = wanted([...due.due_today, ...upcoming]);
    }
    const have = new Map(mine.map((n) => [n.identifier, n]));
    for (const [id, n] of have) {
      if (want.get(id)?.sig !== sigOf(n)) await Notifications.cancelScheduledNotificationAsync(id);
    }
    const soonest = [...want.values()].sort((x, y) => x.at.getTime() - y.at.getTime()).slice(0, LIMIT);
    for (const w of soonest) {
      const kept = have.get(w.id);
      if (kept && sigOf(kept) === w.sig) continue;
      await Notifications.scheduleNotificationAsync({
        identifier: w.id,
        content: { title: w.title, body: w.body, data: { sig: w.sig } },
        trigger: { type: Notifications.SchedulableTriggerInputTypes.DATE, date: w.at },
      });
    }
  } catch (e) {
    // A failed sync (hub unreachable, permission denied) leaves existing reminders as they are; the next sync retries.
    console.warn('syncReminders failed', e);
  } finally {
    running = false;
    if (again) { again = false; void syncReminders(); }
  }
}
