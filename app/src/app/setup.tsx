import * as Clipboard from 'expo-clipboard';
import { useEffect, useState } from 'react';
import { Alert, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';

import Capture from '../../modules/capture/src/CaptureModule';
import { parsePairingLink } from '../lib/config';
import { verifyAndSave } from '../lib/pair';
import { setPendingPairing } from '../lib/pendingPairing';
import { useHub } from '../lib/HubContext';
import { useTheme } from '../lib/theme';

export default function SetupScreen() {
  const t = useTheme();
  const { config, update } = useHub();
  const [url, setUrl] = useState(config?.url ?? '');
  const [token, setToken] = useState('');
  const [result, setResult] = useState<string | null>(null);

  useEffect(() => { if (config) setUrl(config.url); }, [config]);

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
    <ScrollView style={{ backgroundColor: t.bg }} contentContainerStyle={styles.wrap} keyboardShouldPersistTaps="handled">
      <Text style={[styles.h, { color: t.text }]}>Hub</Text>
      <Text style={{ color: t.muted }}>
        The hub runs on your Mac. Run `autoagent serve`, copy the pairing link it prints, then tap Paste pairing link.
      </Text>
      <Pressable onPress={pasteLink} style={[styles.primary, { backgroundColor: t.accent }]} accessibilityRole="button">
        <Text style={styles.primaryText}>Paste pairing link</Text>
      </Pressable>
      <Text style={{ color: t.muted }}>Or enter it by hand:</Text>
      <TextInput value={url} onChangeText={setUrl} placeholder="https://your-mac.tailnet.ts.net:8765"
        autoCapitalize="none" autoCorrect={false} keyboardType="url" placeholderTextColor={t.muted}
        style={[styles.input, { color: t.text, borderColor: t.line, backgroundColor: t.card }]} />
      <TextInput value={token} onChangeText={setToken} placeholder={config ? 'token (leave blank to keep current)' : 'token'}
        autoCapitalize="none" autoCorrect={false} secureTextEntry placeholderTextColor={t.muted}
        style={[styles.input, { color: t.text, borderColor: t.line, backgroundColor: t.card }]} />
      <Pressable onPress={() => pair(url, token)} style={[styles.secondary, { borderColor: t.accent }]} accessibilityRole="button">
        <Text style={{ color: t.accent, fontWeight: '600' }}>Save and test</Text>
      </Pressable>
      {result ? <Text style={{ color: result.startsWith('Failed') ? t.bad : t.text }}>{result}</Text> : null}

      {Platform.OS === 'ios' ? (
        <View style={{ gap: 8, marginTop: 16 }}>
          <Text style={[styles.h, { color: t.text }]}>Permissions</Text>
          <Text style={{ color: t.muted }}>Microphone and Speech Recognition are required. Notifications let the app tell you when a call stopped listening.</Text>
          <Pressable onPress={permissions} style={[styles.secondary, { borderColor: t.accent }]} accessibilityRole="button">
            <Text style={{ color: t.accent, fontWeight: '600' }}>Request permissions</Text>
          </Pressable>
        </View>
      ) : null}

      <Text style={[styles.h, { color: t.text, marginTop: 16 }]}>Privacy</Text>
      <Text style={{ color: t.muted }}>
        Audio never leaves this iPhone. It is transcribed on-device and only the text is sent to your hub. The hub sends short
        text windows to Claude Haiku to decide what an agent would do. Nothing is acted on.
      </Text>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  wrap: { padding: 16, gap: 10 },
  h: { fontSize: 17, fontWeight: '700' },
  input: { borderWidth: 1, borderRadius: 8, padding: 10, fontSize: 15 },
  primary: { borderRadius: 12, paddingVertical: 14, alignItems: 'center' },
  primaryText: { color: 'white', fontWeight: '700', fontSize: 16 },
  secondary: { borderWidth: 1, borderRadius: 10, paddingVertical: 10, alignItems: 'center' },
});
