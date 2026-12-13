import { Pressable, View } from 'react-native';

import { Txt } from './Text';
import { space, useTheme } from './theme';

/** The "this is happening now" marker: a green dot and a short label (green, so it never reads as an error). Pinned in the sidebar and above the tab bar. */
export function LiveRow({ title, detail, label = 'Live', tone = 'ok', onPress }: { title: string; detail?: string; label?: string; tone?: 'ok' | 'warn'; onPress?: () => void }) {
  const t = useTheme();
  return (
    <Pressable onPress={onPress} accessibilityRole="link" accessibilityLabel={`${label}: ${title}`} testID="live-row"
      style={(s) => ({ flexDirection: 'row', alignItems: 'center', gap: space.s, minHeight: 32, paddingHorizontal: 10, borderRadius: 7, backgroundColor: tone === 'ok' ? t.okBg : t.warnBg, opacity: s.pressed ? 0.8 : 1 })}>
      <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: t[tone] }} />
      <Txt v="small" weight="600" tone={tone}>{label}</Txt>
      <Txt v="small" tone={tone} numberOfLines={1} style={{ flex: 1 }}>{title}</Txt>
      {detail ? <Txt v="label" weight="400" tone={tone} num>{detail}</Txt> : null}
    </Pressable>
  );
}
