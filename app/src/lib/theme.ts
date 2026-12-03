import { useColorScheme } from 'react-native';

export function useTheme() {
  const dark = useColorScheme() === 'dark';
  return {
    dark,
    bg: dark ? '#0f1115' : '#f6f7f9',
    card: dark ? '#181b22' : '#ffffff',
    text: dark ? '#e7e9ee' : '#1a1d23',
    muted: dark ? '#8a91a1' : '#5f6675',
    line: dark ? '#262a34' : '#e3e6eb',
    accent: '#4f7cff',
    ok: '#2da44e',
    bad: '#e5534b',
    warn: '#c69026',
  };
}
