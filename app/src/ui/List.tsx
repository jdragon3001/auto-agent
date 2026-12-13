import { ReactNode } from 'react';
import { Platform, Pressable, View, ViewStyle } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useWide } from './Layout';
import { Txt } from './Text';
import { space, useTheme } from './theme';

/** Soft colour change on hover (web only; native has no hover). */
export const fade = (Platform.OS === 'web' ? { transitionProperty: 'background-color, border-color, opacity', transitionDuration: '120ms' } : {}) as ViewStyle;

/** Horizontal gutter shared by every list, header and group. */
export const useGutter = () => (useWide() ? 18 : 16);

/**
 * One row of a list: a lead slot, a title that wraps to two lines, a trailing value, and
 * whatever the screen puts underneath (tags, a summary). Nothing in it can push past the edge.
 */
export function ListRow({ title, titleLines = 2, lead, trail, selected, dim, onPress, children, a11yLabel, testID, indent }: {
  title: string; titleLines?: number; lead?: ReactNode; trail?: ReactNode; selected?: boolean; dim?: boolean;
  onPress?: () => void; children?: ReactNode; a11yLabel?: string; testID?: string; indent?: boolean;
}) {
  const t = useTheme();
  const g = useGutter();
  return (
    <Pressable testID={testID} onPress={onPress} accessibilityRole="button" accessibilityLabel={a11yLabel ?? title} accessibilityState={{ selected: !!selected }}
      style={(s) => [{
        flexDirection: 'row', alignItems: 'flex-start', gap: space.m, paddingLeft: g + (indent ? 14 : 0), paddingRight: g, paddingVertical: 10,
        borderBottomWidth: 1, borderBottomColor: t.line, minWidth: 0,
        backgroundColor: selected ? t.sel : (s as { hovered?: boolean }).hovered || s.pressed ? t.hover : 'transparent',
      }, fade]}>
      {lead ? <View style={{ minHeight: 21, justifyContent: 'center' }}>{lead}</View> : null}
      <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
        <Txt weight="500" tone={dim ? 'muted' : 'text'} numberOfLines={titleLines}>{title}</Txt>
        {children}
      </View>
      {trail ? <View style={{ minHeight: 21, justifyContent: 'center', flexShrink: 0 }}>{typeof trail === 'string' ? <Txt v="label" weight="400" tone="faint" num>{trail}</Txt> : trail}</View> : null}
    </Pressable>
  );
}

/** A group's heading inside a list: DUE TODAY, a project, a day. Level 2 sits under a level-1 group. */
export function GroupHeader({ title, count, level = 1, right }: { title: string; count?: number | string; level?: 1 | 2; right?: ReactNode }) {
  const t = useTheme();
  const g = useGutter();
  return (
    <View accessibilityRole="header" style={{ flexDirection: 'row', alignItems: 'center', gap: space.s, paddingLeft: g + (level === 2 ? 14 : 0), paddingRight: g, paddingTop: level === 1 ? 16 : 8, paddingBottom: 6,
      backgroundColor: t.bg, borderBottomWidth: 1, borderBottomColor: t.line }}>
      <Txt v="label" tone={level === 1 ? 'muted' : 'faint'} numberOfLines={1} style={{ flexShrink: 1, textTransform: 'uppercase', letterSpacing: 0.5 }}>{title}</Txt>
      {count !== undefined && count !== '' ? <Txt v="label" weight="400" tone="faint" num>{String(count)}</Txt> : null}
      <View style={{ flex: 1 }} />
      {right}
    </View>
  );
}

/** The top of a list pane: title, a status slot on the right (e.g. Live), then the screen's controls. */
export function ListHeader({ title, subtitle, right, children, flush }: { title: string; subtitle?: string; right?: ReactNode; children?: ReactNode; flush?: boolean }) {
  const t = useTheme();
  const wide = useWide();
  const g = useGutter();
  const top = useSafeAreaInsets().top;
  return (
    <View style={{ paddingHorizontal: g, paddingTop: (Platform.OS === 'web' ? 0 : top) + (wide ? 16 : 12), paddingBottom: flush ? 0 : space.m, gap: space.m, borderBottomWidth: flush ? 0 : 1, borderBottomColor: t.line, backgroundColor: t.bg }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.s, minWidth: 0 }}>
        <Txt v="title" accessibilityRole="header" numberOfLines={1} style={{ flexShrink: 1 }}>{title}</Txt>
        {subtitle ? <Txt v="small" tone="faint" num numberOfLines={1} style={{ flexShrink: 1 }}>{subtitle}</Txt> : null}
        <View style={{ flex: 1 }} />
        {right}
      </View>
      {children}
    </View>
  );
}
