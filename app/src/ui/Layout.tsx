import { ReactNode } from 'react';
import { Platform, RefreshControl, ScrollView, StyleProp, useWindowDimensions, View, ViewStyle } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Button } from './Button';
import { Txt } from './Text';
import { space, useTheme } from './theme';

/** Wide screens get the sidebar and side-by-side list and detail. */
export function useWide() {
  return useWindowDimensions().width >= 900;
}

/** A scrolling page with the app's background, padding and reading width. */
export function Screen({ children, maxWidth = 820, refreshing, onRefresh, pad = true, style }: {
  children: ReactNode; maxWidth?: number; refreshing?: boolean; onRefresh?: () => void; pad?: boolean; style?: StyleProp<ViewStyle>;
}) {
  const t = useTheme();
  const top = useSafeAreaInsets().top;
  const wide = useWide();
  return (
    <ScrollView
      style={[{ flex: 1, backgroundColor: t.bg }, style]}
      contentContainerStyle={{ paddingTop: Platform.OS === 'web' ? 0 : top, paddingBottom: 48 }}
      keyboardShouldPersistTaps="handled"
      showsVerticalScrollIndicator={Platform.OS === 'web' && wide}
      refreshControl={onRefresh && Platform.OS !== 'web' ? <RefreshControl refreshing={!!refreshing} onRefresh={onRefresh} tintColor={t.faint} /> : undefined}>
      <View style={[{ width: '100%', maxWidth, alignSelf: 'center' }, pad ? { paddingHorizontal: wide ? 28 : 16, paddingTop: wide ? 22 : 12 } : null]}>
        {children}
      </View>
    </ScrollView>
  );
}

/** The page's title: large on a phone, compact on a wide screen. */
export function PageHeader({ title, subtitle, right }: { title: string; subtitle?: string; right?: ReactNode }) {
  const wide = useWide();
  return (
    <View style={{ marginBottom: subtitle ? space.xl : space.l }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.m }}>
        <Txt v={wide ? 'title' : 'display'} accessibilityRole="header" style={{ flex: 1 }}>{title}</Txt>
        {right}
      </View>
      {subtitle ? <Txt v="small" tone="muted" style={{ marginTop: 4 }}>{subtitle}</Txt> : null}
    </View>
  );
}

/** Back to the list, at the top left, on a phone only. */
export function BackButton({ label, onPress }: { label: string; onPress: () => void }) {
  if (useWide()) return null;
  return <Button variant="quiet" icon="chevron-left" label={label} onPress={onPress} style={{ alignSelf: 'flex-start', marginLeft: -10, marginBottom: 4 }} />;
}

/** List beside detail on a wide screen; one or the other on a phone. */
export function Split({ list, detail, showDetail }: { list: ReactNode; detail: ReactNode; showDetail: boolean }) {
  const t = useTheme();
  const wide = useWide();
  if (!wide) return <View style={{ flex: 1, backgroundColor: t.bg }}>{showDetail ? detail : list}</View>;
  return (
    <View style={{ flex: 1, flexDirection: 'row', backgroundColor: t.bg }}>
      <View style={{ width: 368, borderRightWidth: 1, borderRightColor: t.line }}>{list}</View>
      <View style={{ flex: 1, minWidth: 0 }}>{detail}</View>
    </View>
  );
}
