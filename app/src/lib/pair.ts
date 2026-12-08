import { Platform } from 'react-native';

import Capture from '../../modules/capture/src/CaptureModule';
import { HubConfig, isAllowedHubUrl, normalizeUrl } from './config';
import { makeApi } from '../data/api';

/** Verify the hub and token, then save them for the app and the native uploader. */
export async function verifyAndSave(cfg: HubConfig, update: (c: HubConfig) => Promise<void>): Promise<string> {
  const c = { url: normalizeUrl(cfg.url), token: cfg.token.trim() };
  if (!isAllowedHubUrl(c.url) || !c.token) throw new Error('Need an https:// hub URL and a token.');
  const api = makeApi(c);
  await api.health();
  const s = await api.stats(); // proves the token works
  await update(c);
  if (Platform.OS === 'ios') Capture.configure(c.url, c.token, 'iphone');
  return `Paired. Hub has ${s.events} events and ${s.detections} detections.`;
}
