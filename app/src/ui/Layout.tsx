import { ComponentRef, ReactNode, Ref } from 'react';
import { Platform, RefreshControl, ScrollView, ScrollViewProps, StyleProp, useWindowDimensions, View, ViewStyle } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Button } from './Button';
import { HStack } from './Surface';
import { Txt } from './Text';
import { space, useTheme } from './theme';

/** List beside detail: from a tablet-width window up. A phone shows one at a time. */
export const SPLIT_AT = 700;
export function useWide() {
  return useWindowDimensions().width >= SPLIT_AT;
}

/** The sidebar replaces the tab bar on a desktop-width window. */
export function useSidebar() {
  return useWindowDimensions().width >= 900;
}

/** A scrolling page with the app's background, padding and reading width. */
export function Screen({ children, maxWidth = 820, refreshing, onRefresh, pad = true, style, scrollRef, scrollProps }: {
  scrollRef?: Ref<ComponentRef<typeof ScrollView>>; scrollProps?: ScrollViewProps;
  children: ReactNode; maxWidth?: number; refreshing?: boolean; onRefresh?: () => void; pad?: boolean; style?: StyleProp<ViewStyle>;
}) {
  const t = useTheme();
  const top = useSafeAreaInsets().top;
  const wide = useWide();
  return (
    <ScrollView
      ref={scrollRef}
      {...scrollProps}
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
  return (
    <View style={{ marginBottom: subtitle ? space.xl : space.l }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.m }}>
        <Txt v="title" accessibilityRole="header" style={{ flex: 1 }}>{title}</Txt>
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
  const listWidth = useSidebar() ? 380 : 320;
  if (!wide) return <View style={{ flex: 1, backgroundColor: t.bg }}><View style={{ flex: 1, width: '100%', maxWidth: 760, alignSelf: 'center' }}>{showDetail ? detail : list}</View></View>;
  return (
    <View style={{ flex: 1, flexDirection: 'row', backgroundColor: t.bg }}>
      <View style={{ width: listWidth, borderRightWidth: 1, borderRightColor: t.line }}>{list}</View>
      <View style={{ flex: 1, minWidth: 0 }}>{detail}</View>
    </View>
  );
}

/** The top of an open item: back link (phone), title, one line of facts, controls on the right, tags below. A long title steps down in size instead of filling the screen. */
export function DetailHeader({ back, title, meta, right, children }: { back?: ReactNode; title: string; meta?: string; right?: ReactNode; children?: ReactNode }) {
  const wide = useWide();
  return (
    <View style={{ paddingHorizontal: wide ? 28 : 16, paddingTop: wide ? 22 : 8, paddingBottom: 14, gap: space.m, minWidth: 0 }}>
      {back}
      <HStack wrap align="flex-start" gap={space.l}>
        <View style={{ flexGrow: 1, flexBasis: 200, minWidth: 0 }}>
          <Txt v={title.length > 90 ? 'heading' : 'title'} accessibilityRole="header" style={title.length > 90 ? { fontSize: 15, lineHeight: 22, fontWeight: '600' } : undefined}>{title}</Txt>
          {meta ? <Txt v="small" tone="muted" num style={{ marginTop: 4 }}>{meta}</Txt> : null}
        </View>
        {wide ? right : null}
      </HStack>
      {children}
      {wide ? null : right}
    </View>
  );
}
