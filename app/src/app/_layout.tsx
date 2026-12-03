import { Tabs } from 'expo-router/js-tabs';
import { StatusBar } from 'expo-status-bar';

import { HubProvider } from '../lib/HubContext';
import { LinkHandler } from '../lib/LinkHandler';
import { PairConfirm } from '../lib/PairConfirm';
import { useTheme } from '../lib/theme';

export default function Layout() {
  const t = useTheme();
  return (
    <HubProvider>
      <StatusBar style={t.dark ? 'light' : 'dark'} />
      <LinkHandler />
      <PairConfirm />
      <Tabs
        screenOptions={{
          headerStyle: { backgroundColor: t.bg },
          headerTintColor: t.text,
          tabBarStyle: { backgroundColor: t.card, borderTopColor: t.line },
          tabBarActiveTintColor: t.accent,
          tabBarInactiveTintColor: t.muted,
          tabBarIconStyle: { display: 'none' },
          tabBarLabelStyle: { fontSize: 14, fontWeight: '600' },
        }}>
        <Tabs.Screen name="index" options={{ title: 'Listen' }} />
        <Tabs.Screen name="log" options={{ title: 'Activity' }} />
        <Tabs.Screen name="setup" options={{ title: 'Setup' }} />
        <Tabs.Screen name="import" options={{ href: null, title: 'Import recording' }} />
      </Tabs>
    </HubProvider>
  );
}
