import { Platform, Text, TextProps, TextStyle } from 'react-native';

import { font, mono, useTheme } from './theme';

const bump = Platform.OS === 'web' ? 0 : 1;
const variants: Record<string, TextStyle> = {
  display: { fontSize: 26, fontWeight: '700', letterSpacing: -0.4, lineHeight: 32 },
  title: { fontSize: 20, fontWeight: '600', letterSpacing: -0.2, lineHeight: 27 },
  heading: { fontSize: 15 + bump, fontWeight: '600', lineHeight: 21 + bump },
  bodyL: { fontSize: 15 + bump, lineHeight: 24 + bump },
  body: { fontSize: 14 + bump, lineHeight: 21 + bump },
  small: { fontSize: 13 + bump, lineHeight: 19 + bump },
  label: { fontSize: 12, fontWeight: '600', lineHeight: 16, letterSpacing: 0.1 },
  mono: { fontSize: 12.5, lineHeight: 20, fontFamily: mono },
};

export type Tone = 'text' | 'muted' | 'faint' | 'acc' | 'ok' | 'warn' | 'bad' | 'onAcc';
type Props = TextProps & { v?: keyof typeof variants; tone?: Tone; weight?: TextStyle['fontWeight']; num?: boolean };

/** All text in the app: one type scale, one set of colour roles. */
export function Txt({ v = 'body', tone = 'text', weight, num, style, ...rest }: Props) {
  const t = useTheme();
  return (
    <Text
      {...rest}
      style={[
        { color: t[tone], fontFamily: v === 'mono' ? mono : font },
        variants[v],
        weight ? { fontWeight: weight } : null,
        num ? { fontVariant: ['tabular-nums'] } : null,
        style,
      ]}
    />
  );
}
