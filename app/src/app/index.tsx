import * as Clipboard from 'expo-clipboard';
import * as DocumentPicker from 'expo-document-picker';
import { useEvent } from 'expo';
import { useEffect, useState } from 'react';
import { Alert, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import Capture from '../../modules/capture/src/CaptureModule';
import type { CaptureStatus, SegmentEvent } from '../../modules/capture/src/Capture.types';
import { useHub } from '../lib/HubContext';
import { useTheme } from '../lib/theme';

export default function ListenScreen() {
  const t = useTheme();
  const { config } = useHub();
  const [status, setStatus] = useState<CaptureStatus>(() => Capture.getStatus());
  const [segments, setSegments] = useState<SegmentEvent[]>([]);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const statusEvent = useEvent(Capture, 'onStatus');
  const segEvent = useEvent(Capture, 'onSegment');

  useEffect(() => { if (statusEvent) setStatus(statusEvent); }, [statusEvent]);
  useEffect(() => { if (segEvent) setSegments((s) => [segEvent, ...s].slice(0, 50)); }, [segEvent]);

  // Keep the native module's hub settings in sync with what Setup saved.
  useEffect(() => {
    if (config && Platform.OS === 'ios') Capture.configure(config.url, config.token, 'iphone');
  }, [config]);

  const listening = status.wantListening && status.state !== 'idle';

  async function toggle() {
    if (!config) return Alert.alert('Pair with the hub first', 'Open the Setup tab.');
    try {
      if (listening) {
        await Capture.stop();
      } else {
        const p = await Capture.requestPermissions();
        if (!p.microphone || !p.speech) {
          return Alert.alert('Permission needed', 'Allow Microphone and Speech Recognition in Settings → autoagent.');
        }
        setBusy('Starting… (first start downloads the speech model)');
        await Capture.start();
      }
    } catch (e) {
      Alert.alert('Could not start', String((e as Error).message ?? e));
    } finally {
      setBusy(null);
      setStatus(Capture.getStatus());
    }
  }

  async function importAudio(uri: string, name: string) {
    setBusy(`Transcribing ${name}…`);
    try {
      const text = await Capture.transcribeFile(uri);
      if (!text.trim()) throw new Error('No speech found in that file');
      Capture.submitText(text, 'call_transcript', `Call recording: ${name}`);
      Alert.alert('Call transcript added', `${text.length} characters sent to the hub.`);
    } catch (e) {
      Alert.alert('Could not transcribe', String((e as Error).message ?? e));
    } finally {
      setBusy(null);
      setStatus(Capture.getStatus());
    }
  }

  async function pickAudio() {
    const r = await DocumentPicker.getDocumentAsync({ type: 'audio/*', copyToCacheDirectory: true });
    if (!r.canceled && r.assets[0]) importAudio(r.assets[0].uri, r.assets[0].name);
  }

  async function pasteTranscript() {
    const text = (await Clipboard.getStringAsync()).trim();
    if (text.length < 20) return Alert.alert('Clipboard is empty', 'Copy the transcript from Notes first.');
    Capture.submitText(text, 'call_transcript', 'Pasted call transcript');
    Alert.alert('Call transcript added', `${text.length} characters sent to the hub.`);
  }

  function sendNote() {
    if (!note.trim()) return;
    Capture.submitText(note.trim(), 'manual', 'Typed note');
    setNote('');
  }

  const stateColor = { listening: t.ok, starting: t.warn, interrupted: t.warn, error: t.bad, idle: t.muted }[status.state];

  return (
    <ScrollView style={{ backgroundColor: t.bg }} contentContainerStyle={styles.wrap} keyboardShouldPersistTaps="handled">
      <Pressable
        accessibilityRole="button"
        onPress={toggle}
        disabled={!!busy}
        style={[styles.big, { backgroundColor: listening ? t.bad : t.accent, opacity: busy ? 0.6 : 1 }]}>
        <Text style={styles.bigText}>{listening ? 'Stop listening' : 'Start listening'}</Text>
      </Pressable>

      <View style={[styles.card, { backgroundColor: t.card, borderColor: t.line }]}>
        <Text style={[styles.state, { color: stateColor }]}>● {status.state}</Text>
        {busy ? <Text style={{ color: t.muted }}>{busy}</Text> : null}
        {status.error ? <Text style={{ color: t.warn }}>{status.error}</Text> : null}
        <Text style={{ color: t.muted }}>
          {status.segments} phrases heard · {status.sent} sent · {status.queued} waiting to upload
        </Text>
        {status.uploadError ? <Text style={{ color: t.warn }}>Upload: {status.uploadError}</Text> : null}
        {!config ? <Text style={{ color: t.bad }}>Not paired with a hub. Open Setup.</Text> : (
          <Text style={{ color: t.muted }}>Hub: {config.url.replace(/^https?:\/\//, '')}</Text>
        )}
      </View>

      <Text style={[styles.h, { color: t.text }]}>Add to the log</Text>
      <View style={[styles.card, { backgroundColor: t.card, borderColor: t.line }]}>
        <TextInput
          value={note}
          onChangeText={setNote}
          placeholder="Type a note, e.g. I'll send Alex the deck tonight"
          placeholderTextColor={t.muted}
          multiline
          style={[styles.input, { color: t.text, borderColor: t.line }]}
        />
        <View style={styles.row}>
          <Btn label="Send note" onPress={sendNote} />
          <Btn label="Paste call transcript" onPress={pasteTranscript} />
          <Btn label="Import call recording" onPress={pickAudio} />
        </View>
      </View>

      <Text style={[styles.h, { color: t.text }]}>Heard recently</Text>
      {segments.length === 0 ? <Text style={{ color: t.muted }}>Nothing yet.</Text> : null}
      {segments.map((s, i) => (
        <Text key={`${s.ts}-${i}`} style={[styles.seg, { color: t.text, borderColor: t.line }]}>
          <Text style={{ color: t.muted }}>{new Date(s.ts * 1000).toLocaleTimeString()}  </Text>
          {s.text}
        </Text>
      ))}
    </ScrollView>
  );
}

function Btn({ label, onPress }: { label: string; onPress: () => void }) {
  const t = useTheme();
  return (
    <Pressable onPress={onPress} style={[styles.btn, { borderColor: t.accent }]} accessibilityRole="button">
      <Text style={{ color: t.accent, fontWeight: '600' }}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  wrap: { padding: 16, gap: 12 },
  big: { borderRadius: 16, paddingVertical: 22, alignItems: 'center' },
  bigText: { color: 'white', fontSize: 20, fontWeight: '700' },
  card: { borderWidth: 1, borderRadius: 12, padding: 12, gap: 6 },
  state: { fontSize: 16, fontWeight: '700' },
  h: { fontSize: 16, fontWeight: '700', marginTop: 8 },
  input: { borderWidth: 1, borderRadius: 8, padding: 10, minHeight: 60, textAlignVertical: 'top' },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  btn: { borderWidth: 1, borderRadius: 8, paddingVertical: 8, paddingHorizontal: 10 },
  seg: { paddingVertical: 6, borderBottomWidth: StyleSheet.hairlineWidth },
});
