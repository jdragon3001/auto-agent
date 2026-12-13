import * as Clipboard from 'expo-clipboard';
import { useState } from 'react';
import { Alert, Platform } from 'react-native';

import Capture from '../../../modules/capture/src/CaptureModule';
import { parsePairingLink } from '../../lib/config';
import { useHub } from '../../lib/HubContext';
import { verifyAndSave } from '../../lib/pair';
import { setPendingPairing } from '../../lib/pendingPairing';
import { BackButton, Button, Card, Field, PageHeader, Screen, Section, Txt, VStack, space } from '../../ui';
import { router } from 'expo-router';

/** Pair this iPhone with the hub on the Mac, and grant the microphone. */
export function SetupScreen() {
  const { config } = useHub();
  return <Inner key={config?.url ?? ''} />;
}

function Inner() {
  const { config, update } = useHub();
  const [url, setUrl] = useState(config?.url ?? '');
  const [token, setToken] = useState('');
  const [result, setResult] = useState<string | null>(null);

  async function pair(u: string, tok: string) {
    setResult('Checking…');
    try {
      setResult(await verifyAndSave({ url: u, token: tok.trim() || config?.token || '' }, update));
      setToken('');
    } catch (e) {
      setResult(`Failed: ${(e as Error).message}`);
    }
  }

  async function pasteLink() {
    const c = parsePairingLink(await Clipboard.getStringAsync());
    if (!c) return Alert.alert('No pairing link on the clipboard', 'Copy the autoagent://pair… link the hub printed (https only).');
    setPendingPairing(c); // same confirmation sheet as an opened link
  }

  async function permissions() {
    const p = await Capture.requestPermissions();
    Alert.alert('Permissions', `Microphone: ${p.microphone ? 'yes' : 'no'}\nSpeech: ${p.speech ? 'yes' : 'no'}\nNotifications: ${p.notifications ? 'yes' : 'no'}`);
  }

  return (
    <Screen>
      <BackButton label="More" onPress={() => (router.canGoBack() ? router.back() : router.replace('/more'))} />
      <PageHeader title="Hub pairing" subtitle="The hub runs on your Mac. Run `autoagent serve`, copy the pairing link it prints, then paste it here." />
      <Section title="Pair">
        <Button size="l" variant="primary" label="Paste pairing link" onPress={pasteLink} />
        <Txt v="small" tone="muted" style={{ marginTop: space.s }}>Or enter it by hand:</Txt>
        <Txt v="label" tone="muted">Hub address</Txt>
        <Field value={url} onChangeText={setUrl} placeholder="https://your-mac.tailnet.ts.net:8765" autoCapitalize="none" autoCorrect={false} keyboardType="url" />
        <Txt v="label" tone="muted">Pairing token</Txt>
        <Field value={token} onChangeText={setToken} placeholder={config ? 'token (leave blank to keep current)' : 'token'} autoCapitalize="none" autoCorrect={false} secureTextEntry />
        <Button label="Save and test" onPress={() => pair(url, token)} />
        {result ? <Txt v="small" tone={result.startsWith('Failed') ? 'bad' : 'text'}>{result}</Txt> : null}
      </Section>
      {Platform.OS === 'ios' ? (
        <Section title="Permissions" hint="Microphone and Speech Recognition are required. Notifications let the app tell you when a call stopped listening.">
          <Button label="Request permissions" onPress={permissions} />
        </Section>
      ) : null}
      <Section title="Privacy">
        <Card>
          <VStack>
            <Txt v="small" tone="muted">
              Speech is transcribed on this iPhone and the text is sent to your hub. While listening, the microphone’s audio is also sent to your
              own Mac, so voices can be told apart; the Mac deletes it once each conversation is over. The hub sends text to Claude to write notes
              and log what an agent would do. Nothing is acted on.
            </Txt>
          </VStack>
        </Card>
      </Section>
    </Screen>
  );
}
