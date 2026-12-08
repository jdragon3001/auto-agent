import { Platform, StyleProp, TextInput, TextInputProps, ViewStyle } from 'react-native';

import { font, mono, radius, useTheme } from './theme';

type Props = TextInputProps & { code?: boolean; grow?: boolean; containerStyle?: StyleProp<ViewStyle> };

/** Every text box in the app. */
export function Field({ code, grow, style, multiline, ...rest }: Props) {
  const t = useTheme();
  return (
    <TextInput
      placeholderTextColor={t.faint}
      multiline={multiline}
      accessibilityLabel={rest.accessibilityLabel ?? rest.placeholder}
      {...rest}
      style={[
        {
          minHeight: Platform.OS === 'web' ? 32 : 44, borderWidth: 1, borderColor: t.line, borderRadius: radius.s + 1,
          backgroundColor: t.panel, color: t.text, paddingHorizontal: 10, paddingVertical: multiline ? 10 : 0,
          fontSize: code ? 12.5 : Platform.OS === 'web' ? 13 : 15, fontFamily: code ? mono : font, lineHeight: multiline ? 20 : undefined,
          textAlignVertical: multiline ? 'top' : 'center',
        },
        grow ? { flexGrow: 1, flexBasis: 180 } : null,
        style,
      ]}
    />
  );
}
