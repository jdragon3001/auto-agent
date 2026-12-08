import { Tabs } from 'expo-router/js-tabs';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { Platform } from 'react-native';

import { Nav } from '../features/nav/Nav';
import { HubProvider } from '../lib/HubContext';
import { LinkHandler } from '../lib/LinkHandler';
import { PairConfirm } from '../lib/PairConfirm';
import { ThemeProvider, useTheme, useWide } from '../ui';

export default function Layout() {
  return (
    <ThemeProvider>
      <HubProvider>
        <Shell />
      </HubProvider>
    </ThemeProvider>
  );
}

const hidden = { href: null } as const;

function Shell() {
  const t = useTheme();
  const wide = useWide();
  useEffect(() => {
    if (Platform.OS !== 'web' || typeof document === 'undefined') return;
    document.documentElement.style.colorScheme = t.dark ? 'dark' : 'light';
    document.body.style.backgroundColor = t.bg;
  }, [t.dark, t.bg]);
  return (
    <>
      <StatusBar style={t.dark ? 'light' : 'dark'} />
      <LinkHandler />
      <PairConfirm />
      <Tabs
        tabBar={(p) => <Nav state={p.state} />}
        screenOptions={{ headerShown: false, tabBarPosition: wide ? 'left' : 'bottom', sceneStyle: { backgroundColor: t.bg } }}>
        <Tabs.Screen name="conversations" options={{ title: 'Conversations' }} />
        <Tabs.Screen name="actions" options={{ title: 'Actions' }} />
        <Tabs.Screen name="topics" options={{ title: 'Topics' }} />
        <Tabs.Screen name="listen" options={{ title: 'Listen' }} />
        <Tabs.Screen name="more" options={{ title: 'More' }} />
        <Tabs.Screen name="system" options={{ title: 'System' }} />
        <Tabs.Screen name="settings" options={{ title: 'Settings' }} />
        <Tabs.Screen name="setup" options={{ title: 'Hub pairing' }} />
        <Tabs.Screen name="index" options={hidden} />
        <Tabs.Screen name="import" options={{ ...hidden, title: 'Import recording' }} />
      </Tabs>
    </>
  );
}
