import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

export type HubConfig = { url: string; token: string };

const KEY = 'aa.hub';

// SecureStore is native-only; the web build (log viewer on Mac/Windows) uses localStorage.
export async function loadConfig(): Promise<HubConfig | null> {
  try {
    const raw = Platform.OS === 'web' ? globalThis.localStorage?.getItem(KEY) : await SecureStore.getItemAsync(KEY);
    if (!raw) return null;
    const c = JSON.parse(raw) as HubConfig;
    return c.url && c.token ? c : null;
  } catch (e) {
    // Keychain unavailable or corrupt entry: behave as unpaired rather than blocking the app.
    console.warn('loadConfig failed', e);
    return null;
  }
}

export async function saveConfig(c: HubConfig): Promise<void> {
  const raw = JSON.stringify({ url: normalizeUrl(c.url), token: c.token.trim() });
  if (Platform.OS === 'web') globalThis.localStorage?.setItem(KEY, raw);
  else await SecureStore.setItemAsync(KEY, raw);
}

export function normalizeUrl(u: string): string {
  return u.trim().replace(/\/+$/, '');
}

/** Pairing link printed by the hub: autoagent://pair?url=<hub>&token=<token> */
export function parsePairingLink(link: string): HubConfig | null {
  const m = link.trim().match(/^autoagent:\/\/+pair\?(.*)$/);
  if (!m) return null;
  const params = new URLSearchParams(m[1]);
  const url = params.get('url');
  const token = params.get('token');
  if (!url || !token || !isAllowedHubUrl(url)) return null;
  return { url: normalizeUrl(url), token };
}

/** Hubs must use HTTPS (the Tailscale serve URL); plain HTTP only for this device itself. */
export function isAllowedHubUrl(u: string): boolean {
  return /^https:\/\/[^/\s]+/i.test(u) || /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?(\/|$)/i.test(u);
}
