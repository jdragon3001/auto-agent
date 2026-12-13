import { Redirect, router } from 'expo-router';
import { Platform } from 'react-native';

import { useHub } from '../../lib/HubContext';
import { Card, HStack, Icon, IconName, PageHeader, Row, Screen, Txt, useSidebar } from '../../ui';

/** On a phone: the places that don't fit in the tab bar. */
export function MoreScreen() {
  const { config } = useHub();
  const wide = useSidebar();
  if (wide) return <Redirect href="/system" />;
  const items: { href: string; label: string; icon: IconName; detail?: string }[] = [
    { href: '/system', label: 'System', icon: 'activity' },
    { href: '/settings', label: 'Settings', icon: 'settings' },
    ...(Platform.OS === 'web' ? [] : [{ href: '/setup', label: 'Hub pairing', icon: 'link' as IconName, detail: config ? 'Paired' : 'Not paired' }]),
  ];
  return (
    <Screen>
      <PageHeader title="More" />
      <Card pad={false}>
        {items.map((it, i) => (
          <Row key={it.href} last={i === items.length - 1} onPress={() => router.push(it.href as never)} a11yLabel={it.label} style={{ minHeight: 52, justifyContent: 'center' }}>
            <HStack gap={12}>
              <Icon name={it.icon} size={17} />
              <Txt style={{ flex: 1 }}>{it.label}</Txt>
              {it.detail ? <Txt v="small" tone="faint">{it.detail}</Txt> : null}
              <Icon name="chevron-right" size={16} tone="faint" />
            </HStack>
          </Row>
        ))}
      </Card>
    </Screen>
  );
}
