import { router } from 'expo-router';
import { Tabs } from 'expo-router/js-tabs';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { Platform } from 'react-native';

import { Nav } from '../features/nav/Nav';
import { ReminderHost } from '../features/notifications/ReminderHost';
import { HubProvider } from '../lib/HubContext';
import { LinkHandler } from '../lib/LinkHandler';
import { PairConfirm } from '../lib/PairConfirm';
import { Command, CommandProvider, ThemeProvider, useSidebar, useTheme } from '../ui';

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
  const wide = useSidebar();
  useEffect(() => {
    if (Platform.OS !== 'web' || typeof document === 'undefined') return;
    document.documentElement.style.colorScheme = t.dark ? 'dark' : 'light';
    document.body.style.backgroundColor = t.bg;
  }, [t.dark, t.bg]);
  const go = (path: string) => () => router.navigate(path as never);
  const commands: Command[] = [
    { id: 'go-conversations', label: 'Go to Conversations', icon: 'message-square', run: go('/conversations') },
    { id: 'go-actions', label: 'Go to Actions', icon: 'check-square', run: go('/actions') },
    { id: 'go-topics', label: 'Go to Topics', icon: 'layers', run: go('/topics') },
    ...(Platform.OS === 'web' ? [] : [{ id: 'go-listen', label: 'Go to Listen', icon: 'mic' as const, run: go('/listen') }]),
    { id: 'go-system', label: 'Go to System', icon: 'activity', run: go('/system') },
    { id: 'go-settings', label: 'Go to Settings', icon: 'settings', run: go('/settings') },
    { id: 'look-light', label: 'Appearance: light', icon: 'sun', run: () => t.setAppearance('light') },
    { id: 'look-dark', label: 'Appearance: dark', icon: 'moon', run: () => t.setAppearance('dark') },
    { id: 'look-system', label: 'Appearance: match system', icon: 'monitor', run: () => t.setAppearance('system') },
  ];
  const searches = [
    { id: 'find-actions', label: 'Search actions for', icon: 'search' as const, run: (q: string) => router.navigate({ pathname: '/actions', params: { q } } as never) },
    { id: 'find-conversations', label: 'Search conversations for', icon: 'search' as const, run: (q: string) => router.navigate({ pathname: '/conversations', params: { q } } as never) },
  ];
  return (
    <CommandProvider commands={commands} searches={searches}>
      <StatusBar style={t.dark ? 'light' : 'dark'} />
      <LinkHandler />
      <PairConfirm />
      <ReminderHost />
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
    </CommandProvider>
  );
}
