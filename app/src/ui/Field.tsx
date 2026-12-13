import { StyleProp, TextInput, TextInputProps, ViewStyle } from 'react-native';

import { useTouch } from './Button';
import { font, mono, radius, useTheme } from './theme';

type Props = TextInputProps & { code?: boolean; grow?: boolean; containerStyle?: StyleProp<ViewStyle> };

/** Every text box in the app. */
export function Field({ code, grow, style, multiline, ...rest }: Props) {
  const t = useTheme();
  const touch = useTouch();
  return (
    <TextInput
      placeholderTextColor={t.faint}
      multiline={multiline}
      accessibilityLabel={rest.accessibilityLabel ?? rest.placeholder}
      {...rest}
      style={[
        {
          minHeight: touch ? 44 : 32, borderWidth: 1, borderColor: t.fieldEdge, borderRadius: radius.s + 1,
          backgroundColor: t.panel, color: t.text, paddingHorizontal: 10, paddingVertical: multiline ? 10 : 0,
          fontSize: code ? 12.5 : touch ? 15 : 13, fontFamily: code ? mono : font, lineHeight: multiline ? 20 : undefined,
          textAlignVertical: multiline ? 'top' : 'center',
        },
        grow ? { flexGrow: 1, flexBasis: 180 } : null,
        style,
      ]}
    />
  );
}
