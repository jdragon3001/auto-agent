import { View } from 'react-native';

import { Icon, type IconName } from './Icon';
import { Txt } from './Text';
import { useTheme } from './theme';

export type BadgeTone = 'neutral' | 'acc' | 'ok' | 'warn' | 'bad';

/** A short status or category tag. */
export function Badge({ label, tone = 'neutral', icon }: { label: string; tone?: BadgeTone; icon?: IconName }) {
  const t = useTheme();
  const c = { neutral: [t.sunk, 'muted'], acc: [t.accBg, 'acc'], ok: [t.okBg, 'ok'], warn: [t.warnBg, 'warn'], bad: [t.badBg, 'bad'] }[tone] as [string, 'muted'];
  return (
    <View style={{ backgroundColor: c[0], borderRadius: 5, paddingHorizontal: 7, minHeight: 20, flexDirection: 'row', alignItems: 'center', gap: 4, alignSelf: 'flex-start' }}>
      {icon ? <Icon name={icon} size={11} tone={c[1]} /> : null}
      <Txt v="label" tone={c[1]} weight="500" numberOfLines={1}>{label}</Txt>
    </View>
  );
}

/** A coloured dot for live state (device running, stopped). */
export function Dot({ on, tone = 'ok' }: { on: boolean; tone?: 'ok' | 'warn' | 'bad' }) {
  const t = useTheme();
  return <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: on ? t[tone] : 'transparent', borderWidth: on ? 0 : 1.5, borderColor: t.faint }} />;
}
