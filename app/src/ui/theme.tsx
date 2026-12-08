import { createContext, ReactNode, useContext, useEffect, useState } from 'react';
import { Platform, useColorScheme } from 'react-native';
import * as SecureStore from 'expo-secure-store';

const light = {
  bg: '#fbfbfc', panel: '#ffffff', sunk: '#f3f4f6', line: '#e6e7eb', hover: '#f2f3f5',
  text: '#1b1c1f', muted: '#565a62', faint: '#6f737b',
  acc: '#4560e6', accBg: '#edf0fd', onAcc: '#ffffff',
  ok: '#1d7a45', okBg: '#e7f4ec', warn: '#8f560a', warnBg: '#fcf1de', bad: '#b9332a', badBg: '#fcebea',
};
const dark: typeof light = {
  bg: '#0f1012', panel: '#15161a', sunk: '#1c1d22', line: '#26282e', hover: '#1d1e23',
  text: '#e9e9ec', muted: '#a3a6ad', faint: '#878b94',
  acc: '#8b9dff', accBg: '#1d2242', onAcc: '#0f1012',
  ok: '#5cc98f', okBg: '#13291d', warn: '#e3ac57', warnBg: '#2b2314', bad: '#f2837a', badBg: '#331b1a',
};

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
