import Feather from '@expo/vector-icons/Feather';
import { ComponentProps } from 'react';

import { Tone } from './Text';
import { useTheme } from './theme';

export type IconName = ComponentProps<typeof Feather>['name'];

/** Line icons only; never emoji. */
export function Icon({ name, size = 15, tone = 'muted', color }: { name: IconName; size?: number; tone?: Tone; color?: string }) {
  const t = useTheme();
  return <Feather name={name} size={size} color={color ?? t[tone]} accessible={false} />;
}
