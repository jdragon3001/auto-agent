import { useState } from 'react';
import { Modal, Pressable, StyleSheet, Text, View } from 'react-native';

import { useHub } from './HubContext';
import { verifyAndSave } from './pair';
import { setPendingPairing, usePendingPairing } from './pendingPairing';
import { useTheme } from './theme';

const host = (u: string) => u.replace(/^https?:\/\//, '').split('/')[0];

/** A pairing link never takes effect without the user confirming the hub it points to. */
export function PairConfirm() {
  const t = useTheme();
  const pending = usePendingPairing();
  const { config, update } = useHub();
  const [result, setResult] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!pending) return null;
  const replacing = config && host(config.url) !== host(pending.url);

  function close() {
    setPendingPairing(null);
    setResult(null);
  }

  async function confirm() {
    if (!pending) return;
    setBusy(true);
    try {
      setResult(await verifyAndSave(pending, update));
    } catch (e) {
      setResult(`Pairing failed: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal transparent animationType="fade" visible onRequestClose={close}>
      <View style={styles.backdrop}>
        <View style={[styles.sheet, { backgroundColor: t.card, borderColor: t.line }]}>
          <Text style={[styles.title, { color: t.text }]}>Pair with this hub?</Text>
          <Text style={{ color: t.text, fontWeight: '700' }}>{host(pending.url)}</Text>
          <Text style={{ color: t.muted }}>
            Everything this iPhone transcribes will be sent to this hub. Only accept a link you created on your own Mac.
          </Text>
          {replacing ? (
            <Text style={{ color: t.bad }}>This replaces your current hub ({host(config!.url)}).</Text>
          ) : null}
          {result ? <Text style={{ color: result.startsWith('Pairing failed') ? t.bad : t.ok }}>{result}</Text> : null}
          <View style={styles.row}>
            {result ? (
              <Pressable onPress={close} style={[styles.btn, { backgroundColor: t.accent }]} accessibilityRole="button">
                <Text style={styles.btnText}>Done</Text>
              </Pressable>
            ) : (
              <>
                <Pressable onPress={close} style={[styles.btn, { borderColor: t.line, borderWidth: 1 }]} accessibilityRole="button">
                  <Text style={{ color: t.text, fontWeight: '600' }}>Cancel</Text>
                </Pressable>
                <Pressable onPress={confirm} disabled={busy} style={[styles.btn, { backgroundColor: t.accent, opacity: busy ? 0.6 : 1 }]} accessibilityRole="button">
                  <Text style={styles.btnText}>{busy ? 'Checking…' : 'Pair'}</Text>
                </Pressable>
              </>
            )}
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, backgroundColor: 'rgba(0,0,0,0.45)', justifyContent: 'center', padding: 24 },
  sheet: { borderRadius: 16, borderWidth: 1, padding: 20, gap: 10 },
  title: { fontSize: 18, fontWeight: '700' },
  row: { flexDirection: 'row', gap: 10, justifyContent: 'flex-end', marginTop: 8 },
  btn: { borderRadius: 10, paddingVertical: 10, paddingHorizontal: 18 },
  btnText: { color: 'white', fontWeight: '700' },
});
