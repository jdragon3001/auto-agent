import { ReactNode } from 'react';
import { Pressable, StyleProp, View, ViewStyle } from 'react-native';

import { Txt } from './Text';
import { radius, space, useTheme } from './theme';

/** A bordered panel that groups related content. */
export function Card({ children, style, pad = true }: { children: ReactNode; style?: StyleProp<ViewStyle>; pad?: boolean }) {
  const t = useTheme();
  return (
    <View style={[{ backgroundColor: t.panel, borderColor: t.line, borderWidth: 1, borderRadius: radius.l, overflow: 'hidden' },
      pad ? { padding: space.l } : null, style]}>
      {children}
    </View>
  );
}

/** One line inside a Card or list; pressable when given onPress. The last one in a group sets last. */
export function Row({ children, onPress, selected, dim, last, style, a11yLabel, testID }: {
  children: ReactNode; onPress?: () => void; selected?: boolean; dim?: boolean; last?: boolean;
  style?: StyleProp<ViewStyle>; a11yLabel?: string; testID?: string;
}) {
  const t = useTheme();
  const base: ViewStyle = { paddingHorizontal: space.l, paddingVertical: space.m, borderBottomWidth: last ? 0 : 1, borderBottomColor: t.line, opacity: dim ? 0.62 : 1 };
  if (!onPress) return <View style={[base, style]}>{children}</View>;
  return (
    <Pressable testID={testID} onPress={onPress} accessibilityRole="button" accessibilityLabel={a11yLabel} accessibilityState={{ selected: !!selected }}
      style={(s) => [base, { backgroundColor: selected ? t.accBg : (s as { hovered?: boolean }).hovered || s.pressed ? t.hover : 'transparent' }, style]}>
      {children}
    </Pressable>
  );
}

/** A small heading over a group of related content. */
export function Section({ title, hint, children, right, style }: { title: string; hint?: string; children?: ReactNode; right?: ReactNode; style?: StyleProp<ViewStyle> }) {
  return (
    <View style={[{ gap: space.s, marginBottom: space.xxl }, style]}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space.s }}>
        <Txt v="label" tone="faint" style={{ flex: 1 }} accessibilityRole="header">{title}</Txt>
        {right}
      </View>
      {hint ? <Txt v="small" tone="muted" style={{ marginTop: -4 }}>{hint}</Txt> : null}
      {children}
    </View>
  );
}

export function HStack({ children, gap = space.s, wrap, align = 'center', style }: { children: ReactNode; gap?: number; wrap?: boolean; align?: ViewStyle['alignItems']; style?: StyleProp<ViewStyle> }) {
  return <View style={[{ flexDirection: 'row', alignItems: align, gap, flexWrap: wrap ? 'wrap' : 'nowrap' }, style]}>{children}</View>;
}

export function VStack({ children, gap = space.s, style }: { children: ReactNode; gap?: number; style?: StyleProp<ViewStyle> }) {
  return <View style={[{ gap }, style]}>{children}</View>;
}

/** A tinted message: an error, a warning or a nudge, with an optional action. */
export function Notice({ tone = 'warn', text, action }: { tone?: 'ok' | 'warn' | 'bad' | 'acc'; text: string; action?: ReactNode }) {
  const t = useTheme();
  const bg = { ok: t.okBg, warn: t.warnBg, bad: t.badBg, acc: t.accBg }[tone];
  return (
    <View style={{ backgroundColor: bg, borderRadius: radius.m, paddingHorizontal: space.m, paddingVertical: 10, flexDirection: 'row', alignItems: 'center', gap: space.s }}>
      <Txt v="small" tone={tone} style={{ flex: 1 }}>{text}</Txt>
      {action}
    </View>
  );
}

export function Empty({ text }: { text: string }) {
  return <Txt v="small" tone="faint" style={{ paddingVertical: space.xl, textAlign: 'center' }}>{text}</Txt>;
}
