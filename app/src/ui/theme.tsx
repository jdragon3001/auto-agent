import { createContext, ReactNode, useContext, useEffect, useState } from 'react';
import { Platform, useColorScheme } from 'react-native';
import * as SecureStore from 'expo-secure-store';

import palette from './palette.json';

const light = palette.light;
const dark: typeof light = palette.dark;

export type Palette = typeof light;
export type Appearance = 'system' | 'light' | 'dark';
export type Theme = Palette & { dark: boolean; appearance: Appearance; setAppearance: (a: Appearance) => void };

/** Spacing steps: tight inside a group, wider between groups. */
export const space = { xs: 4, s: 8, m: 12, l: 16, xl: 24, xxl: 32 } as const;
export const radius = { s: 6, m: 8, l: 10, xl: 14 } as const;
export const font = Platform.select({
  web: 'Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif',
  default: undefined,
});
export const mono = Platform.select({ web: 'ui-monospace, SFMono-Regular, Menlo, monospace', ios: 'Menlo', default: 'monospace' });

const KEY = 'aa.appearance';
const read = async () => (Platform.OS === 'web' ? globalThis.localStorage?.getItem(KEY) : await SecureStore.getItemAsync(KEY).catch(() => null));
const write = (v: string) => (Platform.OS === 'web' ? globalThis.localStorage?.setItem(KEY, v) : SecureStore.setItemAsync(KEY, v).catch(() => {
  // Not saving the look only means it resets next launch; the change still applies now.
}));

const Ctx = createContext<Theme>({ ...dark, dark: true, appearance: 'system', setAppearance: () => {} });

export function ThemeProvider({ children }: { children: ReactNode }) {
  const scheme = useColorScheme();
  const [appearance, setA] = useState<Appearance>('system');
  useEffect(() => { read().then((v) => { if (v === 'light' || v === 'dark' || v === 'system') setA(v); }); }, []);
  const isDark = appearance === 'system' ? scheme === 'dark' : appearance === 'dark';
  const setAppearance = (a: Appearance) => { setA(a); write(a); };
  return <Ctx.Provider value={{ ...(isDark ? dark : light), dark: isDark, appearance, setAppearance }}>{children}</Ctx.Provider>;
}

export const useTheme = () => useContext(Ctx);
