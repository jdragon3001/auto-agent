import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, View } from 'react-native';

import Capture from '../../modules/capture/src/CaptureModule';
import { Button, Card, Screen, Txt, space, useTheme } from '../ui';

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
    <Screen>
      {!text && !err ? (
        <View style={{ alignItems: 'center', gap: space.m, marginTop: 60 }}>
          <ActivityIndicator color={t.faint} />
          <Txt tone="muted">Transcribing on this iPhone…</Txt>
        </View>
      ) : null}
      {err ? <Txt tone="bad">Could not transcribe: {err}</Txt> : null}
      {text ? (
        <Card style={{ gap: space.m }}>
          <Txt v="heading">Sent to the hub ({text.length} characters)</Txt>
          <Txt selectable>{text}</Txt>
        </Card>
      ) : null}
      {text || err ? <Button variant="primary" size="l" label="Done" onPress={() => router.replace('/listen')} style={{ marginTop: space.l }} /> : null}
    </Screen>
  );
}
