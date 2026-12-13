import { useState } from 'react';
import { Modal, View } from 'react-native';

import { Button, Card, HStack, Txt, space, useTheme } from '../ui';
import { useHub } from './HubContext';
import { verifyAndSave } from './pair';
import { setPendingPairing, usePendingPairing } from './pendingPairing';

const host = (u: string) => u.replace(/^https?:\/\//, '').split('/')[0];

/** A pairing link never takes effect without the user confirming the hub it points to. */
export function PairConfirm() {
  const pending = usePendingPairing();
  const t = useTheme();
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
      <View style={{ flex: 1, backgroundColor: t.scrim, justifyContent: 'center', padding: space.xl }}>
        <Card style={{ gap: space.m, padding: space.xl }}>
          <Txt v="title">Pair with this hub?</Txt>
          <Txt weight="600">{host(pending.url)}</Txt>
          <Txt v="small" tone="muted">Everything this iPhone transcribes will be sent to this hub. Only accept a link you created on your own Mac.</Txt>
          {replacing ? <Txt v="small" tone="bad">This replaces your current hub ({host(config!.url)}).</Txt> : null}
          {result ? <Txt v="small" tone={result.startsWith('Pairing failed') ? 'bad' : 'ok'}>{result}</Txt> : null}
          <HStack style={{ justifyContent: 'flex-end', marginTop: space.s }}>
            {result ? <Button variant="primary" label="Done" onPress={close} /> : (
              <>
                <Button label="Cancel" onPress={close} />
                <Button variant="primary" label={busy ? 'Checking…' : 'Pair'} onPress={confirm} disabled={busy} />
              </>
            )}
          </HStack>
        </Card>
      </View>
    </Modal>
  );
}
