import * as Linking from 'expo-linking';
import { router } from 'expo-router';
import { useEffect, useRef } from 'react';

import { parsePairingLink } from './config';
import { useHub } from './HubContext';
import { setPendingPairing } from './pendingPairing';

const AUDIO_EXT = /\.(m4a|mp3|wav|aac|caf|aiff?)$/i;

/** Handles autoagent://pair links and audio files opened into the app. */
export function LinkHandler() {
  const url = Linking.useURL();
  const { ready } = useHub();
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
    if (url.startsWith('file://') && AUDIO_EXT.test(decodeURIComponent(url))) {
      router.push({ pathname: '/import', params: { file: url } });
    }
  }, [url, ready]);

  return null;
}
