import { router } from 'expo-router';
import { ReactNode } from 'react';
import { Platform, View } from 'react-native';

import { useHub } from '../../lib/HubContext';
import { Button, Card, Txt, space, useTheme } from '../../ui';

/** Screens that read the hub show how to connect until it is paired. */
export function HubGate({ children }: { children: ReactNode }) {
  const { config, ready } = useHub();
  const t = useTheme();
  if (!ready) return <View style={{ flex: 1, backgroundColor: t.bg }} />;
  if (config) return <>{children}</>;
  return (
    <View style={{ flex: 1, backgroundColor: t.bg, alignItems: 'center', justifyContent: 'center', padding: space.xl }}>
      <Card style={{ maxWidth: 420, gap: space.m }}>
        <Txt v="heading">Not connected to your hub</Txt>
        {Platform.OS === 'web' ? (
          <Txt v="small" tone="muted">Open the dashboard link that `autoagent serve` printed. It carries the key this page needs.</Txt>
        ) : (
          <>
            <Txt v="small" tone="muted">Pair this iPhone with the hub on your Mac to see conversations and actions.</Txt>
            <Button variant="primary" label="Pair with your hub" onPress={() => router.push('/setup')} />
          </>
        )}
      </Card>
    </View>
  );
}

/** The error from the last load or change, if any. */
export function ErrorLine({ error }: { error: string | null | undefined }) {
  if (!error) return null;
  return <Txt v="small" tone="bad" style={{ marginBottom: space.m }} accessibilityRole="alert">{error}</Txt>;
}
