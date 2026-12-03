import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, ScrollView, Text, View } from 'react-native';

import Capture from '../../modules/capture/src/CaptureModule';
import { useTheme } from '../lib/theme';

/** An audio file (e.g. a call recording) opened into the app: transcribe on device, send text to the hub. */
export default function ImportScreen() {
  const t = useTheme();
  const { file } = useLocalSearchParams<{ file?: string }>();
  const [text, setText] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (!file || started.current) return;
    started.current = true;
    const name = decodeURIComponent(file).split('/').pop() ?? 'recording';
    Capture.transcribeFile(file)
      .then((out) => {
        if (!out.trim()) throw new Error('No speech found in that file.');
        Capture.submitText(out, 'call_transcript', `Call recording: ${name}`);
        setText(out);
      })
      .catch((e) => setErr((e as Error).message));
  }, [file]);

  return (
    <View style={{ flex: 1, backgroundColor: t.bg, padding: 20, gap: 12 }}>
      {!text && !err ? (
        <View style={{ alignItems: 'center', gap: 12, marginTop: 60 }}>
          <ActivityIndicator />
          <Text style={{ color: t.muted }}>Transcribing on this iPhone…</Text>
        </View>
      ) : null}
      {err ? <Text style={{ color: t.bad }}>Could not transcribe: {err}</Text> : null}
      {text ? (
        <>
          <Text style={{ color: t.text, fontWeight: '700', fontSize: 16 }}>Sent to the hub ({text.length} characters)</Text>
          <ScrollView style={{ flex: 1 }}><Text style={{ color: t.text }}>{text}</Text></ScrollView>
        </>
      ) : null}
      {text || err ? (
        <Pressable onPress={() => router.replace('/')} style={{ backgroundColor: t.accent, borderRadius: 10, padding: 12, alignItems: 'center' }}>
          <Text style={{ color: 'white', fontWeight: '700' }}>Done</Text>
        </Pressable>
      ) : null}
    </View>
  );
}
