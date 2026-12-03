import * as Linking from 'expo-linking';
import { router } from 'expo-router';
import { useEffect, useRef } from 'react';

import Capture from '../../modules/capture/src/CaptureModule';
import { parsePairingLink } from './config';
import { useHub } from './HubContext';
import { setPendingPairing } from './pendingPairing';

const AUDIO_EXT = /\.(m4a|mp3|wav|aac|caf|aiff?)$/i;

/** Handles autoagent://pair links and audio files opened into the app. */
export function LinkHandler() {
  const url = Linking.useURL();
  const { ready, config } = useHub();
  const seen = useRef(new Set<string>());

  useEffect(() => {
    if (!url || !ready || seen.current.has(url)) return;
    seen.current.add(url);
    const pairing = parsePairingLink(url);
    if (pairing) {
      // Never apply silently: a link from anywhere could otherwise redirect this phone's transcripts.
      setPendingPairing(pairing);
      return;
    }
    // autoagent://control?action=start|stop&token=<hub token>: remote start/stop from the hub owner.
    // Requires the paired hub's token so an arbitrary link can't switch the microphone on.
    const ctl = url.match(/^autoagent:\/\/+control\?(.*)$/);
    if (ctl) {
      const q = new URLSearchParams(ctl[1]);
      if (config && q.get('token') === config.token) {
        const action = q.get('action');
        if (action === 'start') Capture.start().catch(() => {});
        if (action === 'stop') Capture.stop().catch(() => {});
      }
      return;
    }
    if (url.startsWith('file://') && AUDIO_EXT.test(decodeURIComponent(url))) {
      router.push({ pathname: '/import', params: { file: url } });
    }
  }, [url, ready, config]);

  return null;
}
