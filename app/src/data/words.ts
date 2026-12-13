import { kindName } from './format';
import type { Device, Health, Stats } from './types';

/** The user's words for what the hub calls things. */
const SOURCES: Record<string, string> = {
  imessage: 'iMessage', call_transcript: 'Phone call', mac_mic: 'Mac microphone', phone_mic: 'iPhone microphone', voice_memo: 'Voice memo',
};
export const sourceName = (s: string | null | undefined) => (s ? SOURCES[s] ?? kindName(s) : '');

const TOOLS: Record<string, string> = {
  imessage_send: 'Send iMessage', web_search: 'Web search', web_fetch: 'Read a web page', github: 'GitHub', gmail: 'Gmail', browser: 'Browser',
  calendar: 'Calendar', notion: 'Notion', slack: 'Slack', reminders: 'Reminders',
};
export const toolName = (s: string) => TOOLS[s] ?? kindName(s);

/** The app names the user "You" wherever it labels them. */
export const who = (s: string | null | undefined) => {
  const k = (s || '').toLowerCase();
  return !k || k === 'me' || k === 'owner' ? 'You' : k === 'mic' ? 'Microphone' : s!;
};

/** How sure the AI was, in a word. */
export const sureness = (c: number) => (c >= 0.8 ? 'Sure' : c >= 0.5 ? 'Likely' : 'Unsure');

const DEVICES: Record<string, string> = { iphone: 'iPhone', ipad: 'iPad', mac: 'Mac' };
export const deviceName = (s: string) => DEVICES[s.toLowerCase()] ?? s;

const DEVICE_STATE: Record<string, string> = { listening: 'Listening', idle: 'Idle', stopped: 'Stopped', error: 'Problem' };
export const deviceState = (d: Device) => DEVICE_STATE[d.state] ?? kindName(d.state);

const PARTS: Record<string, string> = { context: 'Context', classifier: 'Classifier', imessage: 'iMessage', conversations: 'Conversations' };
export const partName = (s: string) => PARTS[s] ?? kindName(s);

/** A device that has not reported for a day. */
const QUIET_AFTER = 86400;
const days = (s: number) => (s >= 172800 ? `${Math.round(s / 86400)} days` : `${Math.max(1, Math.round(s / 3600))} h`);

export type Health1 = { tone: 'ok' | 'warn' | 'bad'; title: string; lines: string[] };

/** One honest answer to "is capture healthy?", from the same numbers the System screen shows. */
export function summarize(s: Stats): Health1 {
  const down = Object.entries((s.health || {}) as Health).filter(([, h]) => !h.ok).map(([n]) => partName(n));
  const quiet = Object.entries(s.devices || {}).filter(([, d]) => d.seconds_ago > QUIET_AFTER);
  const lines = [
    ...down.map((n) => `${n} is down`),
    ...(s.run_errors ? [`${s.run_errors.toLocaleString()} classifier error${s.run_errors === 1 ? '' : 's'}`] : []),
    ...quiet.map(([n, d]) => `${deviceName(n)} quiet for ${days(d.seconds_ago)}`),
  ];
  if (down.length) return { tone: 'bad', title: down.length === 1 ? `${down[0]} is down` : `${down.length} parts down`, lines };
  if (lines.length) return { tone: 'warn', title: lines.length === 1 ? lines[0] : `${lines.length} things need a look`, lines };
  return { tone: 'ok', title: 'Everything running', lines: [] };
}
