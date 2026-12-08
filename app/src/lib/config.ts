import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

export type HubConfig = { url: string; token: string };

const KEY = 'aa.hub';
const WEB_TOKEN = 'aa_token';

/**
 * In a browser the dashboard is served by the hub itself, so the hub is this page's own address.
 * The token arrives once in the link's #token= fragment (never sent to the server in a request
 * line) and is kept in localStorage.
 */
function webConfig(): HubConfig | null {
  const ls = globalThis.localStorage;
  const loc = globalThis.location;
  if (!loc) return null;
  const m = loc.hash.match(/token=([^&]+)/);
  if (m) {
    ls?.setItem(WEB_TOKEN, decodeURIComponent(m[1]));
    globalThis.history?.replaceState(null, '', loc.pathname + loc.search);
  }
  const token = ls?.getItem(WEB_TOKEN);
  const url = process.env.EXPO_PUBLIC_HUB_URL || loc.origin;
  return token ? { url: normalizeUrl(url), token } : null;
}

// SecureStore is native-only.
export async function loadConfig(): Promise<HubConfig | null> {
  if (Platform.OS === 'web') return webConfig();
  try {
    const raw = await SecureStore.getItemAsync(KEY);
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
  if (Platform.OS === 'web') globalThis.localStorage?.setItem(WEB_TOKEN, c.token.trim());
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
