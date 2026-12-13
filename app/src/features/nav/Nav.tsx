import { router } from 'expo-router';
import { useEffect, useState } from 'react';
import { Platform, Pressable, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useApi } from '../../data/api';
import { secondsAgo } from '../../data/format';
import { LiveBar } from '../conversations/live';
import type { Stats } from '../../data/types';
import { deviceName, deviceState, summarize } from '../../data/words';
import { Dot, fade, Icon, IconName, Txt, useCommandBar, useSidebar, useTheme } from '../../ui';

type Item = { name: string; label: string; icon: IconName; count?: (s: Stats) => number | undefined };
const SIDEBAR: Item[] = [
  { name: 'conversations', label: 'Conversations', icon: 'message-square' },
  { name: 'actions', label: 'Actions', icon: 'check-square', count: (s) => s.tasks?.open },
  { name: 'topics', label: 'Topics', icon: 'layers' },
  { name: 'system', label: 'System', icon: 'activity' },
  { name: 'settings', label: 'Settings', icon: 'settings' },
];
const TABS: Item[] = [
  { name: 'conversations', label: 'Conversations', icon: 'message-square' },
  { name: 'actions', label: 'Actions', icon: 'check-square' },
  { name: 'topics', label: 'Topics', icon: 'layers' },
  ...(Platform.OS === 'web' ? [] : [{ name: 'listen', label: 'Listen', icon: 'mic' as IconName }]),
  { name: 'more', label: 'More', icon: 'more-horizontal' },
];
const UNDER_MORE = ['more', 'system', 'settings', 'setup'];

type Props = { state: { index: number; routes: { name: string }[] } };

/** The sidebar on a wide screen and the tab bar on a phone: the same places either way. */
export function Nav({ state }: Props) {
  const wide = useSidebar();
  const current = state.routes[state.index]?.name;
  const go = (name: string) => router.navigate(`/${name}` as never);
  return wide ? <Sidebar current={current === 'more' ? 'system' : current === 'setup' ? 'settings' : current} go={go} /> : <TabBar current={current} go={go} />;
}

function useStats() {
  const api = useApi();
  const [stats, setStats] = useState<Stats | null>(null);
  useEffect(() => {
    if (!api) return;
    let live = true;
    const load = () => api.stats().then((s) => live && setStats(s)).catch(() => {
      // The badge and health line keep their last value; the next poll retries.
    });
    load();
    const id = setInterval(load, 30000);
    return () => { live = false; clearInterval(id); };
  }, [api]);
  return stats;
}

function Sidebar({ current, go }: { current: string; go: (n: string) => void }) {
  const t = useTheme();
  const stats = useStats();
  const bar = useCommandBar();
  const health = stats ? summarize(stats) : null;
  return (
    <View accessibilityRole="navigation" style={{ width: 220, backgroundColor: t.panel, borderRightWidth: 1, borderRightColor: t.line, paddingHorizontal: 10, paddingVertical: 14, gap: 2 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 9, paddingHorizontal: 10, paddingBottom: 16, paddingTop: 2 }}>
        <View style={{ width: 22, height: 22, borderRadius: 6, backgroundColor: t.acc, alignItems: 'center', justifyContent: 'center' }}>
          <Icon name="activity" size={13} tone="onAcc" />
        </View>
        <Txt v="small" weight="600">AutoAgent</Txt>
      </View>
      <View style={{ marginBottom: 6 }}><LiveBar /></View>
      {SIDEBAR.map((it) => {
        const on = current === it.name;
        const n = stats && it.count ? it.count(stats) : undefined;
        return (
          <Pressable key={it.name} onPress={() => go(it.name)} accessibilityRole="link" accessibilityState={{ selected: on }}
            style={(s) => [{ flexDirection: 'row', alignItems: 'center', gap: 10, height: 32, paddingHorizontal: 10, borderRadius: 7,
              backgroundColor: on || (s as { hovered?: boolean }).hovered ? t.hover : 'transparent' }, fade]}>
            <Icon name={it.icon} size={15} tone={on ? 'text' : 'faint'} />
            <Txt v="small" weight="500" tone={on ? 'text' : 'muted'} style={{ flex: 1 }}>{it.label}</Txt>
            {n ? <Txt v="label" weight="400" tone="faint" num>{String(n)}</Txt> : null}
          </Pressable>
        );
      })}
      <Pressable onPress={bar.open} accessibilityRole="button" accessibilityLabel="Search and commands"
        style={(s) => [{ flexDirection: 'row', alignItems: 'center', gap: 10, height: 32, paddingHorizontal: 10, borderRadius: 7, marginTop: 6, borderWidth: 1, borderColor: t.line,
          backgroundColor: (s as { hovered?: boolean }).hovered ? t.hover : 'transparent' }, fade]}>
        <Icon name="search" size={14} tone="faint" />
        <Txt v="small" tone="faint" style={{ flex: 1 }}>Search</Txt>
        <Txt v="label" weight="400" tone="faint">⌘K</Txt>
      </Pressable>
      <View style={{ flex: 1 }} />
      {stats ? (
        <View style={{ gap: 6, paddingHorizontal: 10 }}>
          <Txt v="label" tone="faint" style={{ marginBottom: 2 }}>Devices</Txt>
          {Object.entries(stats.devices || {}).map(([name, d]) => (
            <View key={name} style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              <Dot on={d.state === 'listening' && d.seconds_ago < 300} />
              <Txt v="small" style={{ flex: 1 }}>{deviceName(name)}</Txt>
              <Txt v="label" weight="400" tone="faint">{deviceState(d)} · {secondsAgo(d.seconds_ago)}</Txt>
            </View>
          ))}
          <Pressable onPress={() => go('system')} accessibilityRole="link" style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 8, marginTop: 4 }}>
            <Dot on tone={health?.tone ?? 'ok'} />
            <View style={{ flex: 1, gap: 2 }}>
              {(health?.tone === 'ok' ? [health.title] : health?.lines ?? []).slice(0, 3).map((l) => (
                <Txt key={l} v="label" weight="400" tone={health?.tone === 'ok' ? 'faint' : health?.tone}>{l}</Txt>
              ))}
            </View>
          </Pressable>
        </View>
      ) : null}
    </View>
  );
}

function TabBar({ current, go }: { current: string; go: (n: string) => void }) {
  const t = useTheme();
  const bottom = useSafeAreaInsets().bottom;
  return (
    <View style={{ backgroundColor: t.panel, borderTopWidth: 1, borderTopColor: t.line, paddingTop: 4, paddingBottom: Math.max(bottom, 6), paddingHorizontal: 6 }}>
      <LiveBar />
      <View accessibilityRole="tablist" style={{ flexDirection: 'row' }}>
      {TABS.map((it) => {
        const on = current === it.name || (it.name === 'more' && UNDER_MORE.includes(current));
        return (
          <Pressable key={it.name} onPress={() => go(it.name)} accessibilityRole="tab" accessibilityLabel={it.label} accessibilityState={{ selected: on }}
            style={{ flex: 1, minHeight: 48, alignItems: 'center', justifyContent: 'center', gap: 3 }}>
            <Icon name={it.icon} size={20} tone={on ? 'acc' : 'faint'} />
            <Txt v="label" weight="500" tone={on ? 'acc' : 'faint'} >{it.label}</Txt>
          </Pressable>
        );
      })}
      </View>
    </View>
  );
}
