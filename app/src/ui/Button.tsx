import { ActivityIndicator, Platform, Pressable, StyleProp, useWindowDimensions, ViewStyle } from 'react-native';

import { Icon, IconName } from './Icon';
import { Tone, Txt } from './Text';
import { radius, useTheme } from './theme';

export type ButtonVariant = 'primary' | 'secondary' | 'quiet' | 'selected' | 'good' | 'bad';
type Props = {
  label?: string;
  icon?: IconName;
  onPress?: () => void;
  variant?: ButtonVariant;
  size?: 's' | 'm' | 'l';
  disabled?: boolean;
  busy?: boolean;
  /** Required when there is no label. */
  a11yLabel?: string;
  style?: StyleProp<ViewStyle>;
  grow?: boolean;
  testID?: string;
};

const native = Platform.OS !== 'web';
/** Pointer-sized on a wide window; finger-sized on a phone or a narrow one. */
export const useTouch = () => {
  const narrow = useWindowDimensions().width < 900;
  return native || narrow;
};
const heights = (touch: boolean) => (touch ? { s: 36, m: 44, l: 50 } : { s: 26, m: 32, l: 50 });

/** Every button in the app. One filled primary per view; the rest are secondary or quiet. */
export function Button({ label, icon, onPress, variant = 'secondary', size = 'm', disabled, busy, a11yLabel, style, grow, testID }: Props) {
  const t = useTheme();
  const h = heights(useTouch());
  const look = {
    primary: { bg: t.acc, border: t.acc, fg: 'onAcc' as Tone },
    secondary: { bg: t.panel, border: t.line, fg: 'text' as Tone },
    quiet: { bg: 'transparent', border: 'transparent', fg: 'muted' as Tone },
    selected: { bg: t.accBg, border: 'transparent', fg: 'acc' as Tone },
    good: { bg: t.okBg, border: 'transparent', fg: 'ok' as Tone },
    bad: { bg: t.badBg, border: 'transparent', fg: 'bad' as Tone },
  }[variant];
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      disabled={disabled || busy}
      accessibilityRole="button"
      accessibilityLabel={a11yLabel ?? label}
      accessibilityState={{ disabled: !!(disabled || busy), selected: variant === 'selected' || variant === 'good' }}
      style={(s) => {
        const hovered = (s as { hovered?: boolean }).hovered;
        return [
          {
            minHeight: h[size], paddingHorizontal: label ? (size === 's' ? 9 : 12) : 0, minWidth: h[size],
            borderRadius: size === 'l' ? radius.l : 7, borderWidth: 1, borderColor: look.border,
            backgroundColor: hovered && (variant === 'secondary' || variant === 'quiet') ? t.hover : look.bg,
            flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6,
            opacity: disabled ? 0.45 : s.pressed ? 0.75 : 1,
          } as ViewStyle,
          grow ? { flexGrow: 1 } : null,
          style,
        ];
      }}>
      {busy ? <ActivityIndicator size="small" color={t[look.fg]} /> : icon ? <Icon name={icon} size={size === 's' ? 13 : 15} tone={look.fg} /> : null}
      {label ? <Txt v={size === 'l' ? 'heading' : 'small'} weight="500" tone={look.fg} numberOfLines={1}>{label}</Txt> : null}
    </Pressable>
  );
}
