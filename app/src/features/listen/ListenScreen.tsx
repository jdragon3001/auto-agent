import * as Clipboard from 'expo-clipboard';
import * as DocumentPicker from 'expo-document-picker';
import { useEffect, useState } from 'react';
import { Alert, Platform, View } from 'react-native';

import Capture from '../../../modules/capture/src/CaptureModule';
import type { CaptureStatus, SegmentEvent } from '../../../modules/capture/src/Capture.types';
import { clock } from '../../data/format';
import { useHub } from '../../lib/HubContext';
import { Button, Card, Dot, Empty, Field, HStack, Icon, PageHeader, Row, Screen, Section, Txt, VStack, space, useTheme } from '../../ui';

const STATE: Record<string, { text: string; tone: 'ok' | 'warn' | 'bad' | 'faint' }> = {
  listening: { text: 'Listening', tone: 'ok' }, starting: { text: 'Starting', tone: 'warn' }, interrupted: { text: 'Interrupted', tone: 'warn' },
  error: { text: 'Error', tone: 'bad' }, idle: { text: 'Not listening', tone: 'faint' },
};

/** The iPhone's microphone: start and stop listening, add a call, or type a note. */
export function ListenScreen() {
  const t = useTheme();
  const { config } = useHub();
  const [status, setStatus] = useState<CaptureStatus>(() => Capture.getStatus());
  const [segments, setSegments] = useState<SegmentEvent[]>([]);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => {
    const a = Capture.addListener('onStatus', setStatus);
    const b = Capture.addListener('onSegment', (e) => setSegments((s) => [e, ...s].slice(0, 50)));
    return () => { a.remove(); b.remove(); };
  }, []);
  // Keep the native module's hub settings in sync with what Setup saved.
  useEffect(() => { if (config && Platform.OS === 'ios') Capture.configure(config.url, config.token, 'iphone'); }, [config]);

  const listening = status.wantListening && status.state !== 'idle';
  const st = STATE[status.state] ?? STATE.idle;

  async function toggle() {
    if (!config) return Alert.alert('Pair with the hub first', 'Open More, then Hub pairing.');
    try {
      if (listening) {
        await Capture.stop();
      } else {
        const p = await Capture.requestPermissions();
        if (!p.microphone || !p.speech) return Alert.alert('Permission needed', 'Allow Microphone and Speech Recognition in Settings → autoagent.');
        setBusy('Starting… the first start downloads the speech model.');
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

  return (
    <Screen>
      <PageHeader title="Listen" />
      <Card style={{ alignItems: 'center', gap: space.m, paddingVertical: space.xl }}>
        <View style={{ width: 72, height: 72, borderRadius: 36, backgroundColor: listening ? t.okBg : t.accBg, alignItems: 'center', justifyContent: 'center' }}>
          <Icon name="mic" size={30} tone={listening ? 'ok' : 'acc'} />
        </View>
        <HStack gap={8}><Dot on={status.state !== 'idle'} tone={st.tone === 'faint' ? 'ok' : st.tone} /><Txt v="heading" tone={st.tone === 'faint' ? 'text' : st.tone}>{st.text}</Txt></HStack>
        {busy ? <Txt v="small" tone="muted">{busy}</Txt> : null}
        {status.error ? <Txt v="small" tone="warn" style={{ textAlign: 'center' }}>{status.error}</Txt> : null}
        <Txt v="small" tone="muted" style={{ textAlign: 'center' }}>
          {status.segments} phrases heard · {status.sent} sent · {status.queued} waiting to upload
        </Txt>
        {status.uploadError ? <Txt v="small" tone="warn">Upload: {status.uploadError}</Txt> : null}
        {config ? <Txt v="label" weight="400" tone="faint">Hub: {config.url.replace(/^https?:\/\//, '')}</Txt>
          : <Txt v="small" tone="bad">Not paired with a hub. Open More, then Hub pairing.</Txt>}
        <Button size="l" variant={listening ? 'bad' : 'primary'} label={listening ? 'Stop listening' : 'Start listening'} onPress={toggle} disabled={!!busy} style={{ alignSelf: 'stretch' }} />
      </Card>

      <Section title="Add to the log" style={{ marginTop: space.xxl }}>
        <Field multiline value={note} onChangeText={setNote} placeholder="Type a note, e.g. I'll send Alex the deck tonight" style={{ minHeight: 72 }} />
        <HStack wrap>
          <Button label="Send note" icon="send" onPress={sendNote} disabled={!note.trim()} />
          <Button label="Paste call transcript" icon="clipboard" onPress={pasteTranscript} />
          <Button label="Import call recording" icon="upload" onPress={pickAudio} />
        </HStack>
      </Section>

      <Section title="Heard recently">
        {segments.length ? (
          <Card pad={false}>
            {segments.map((s, i) => (
              <Row key={`${s.ts}-${i}`} last={i === segments.length - 1}>
                <VStack gap={2}><Txt v="label" weight="400" tone="faint" num>{clock(s.ts)}</Txt><Txt>{s.text}</Txt></VStack>
              </Row>
            ))}
          </Card>
        ) : <Empty text="Nothing yet." />}
      </Section>
    </Screen>
  );
}
