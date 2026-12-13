import { ReactNode } from 'react';
import { View } from 'react-native';

import { Txt } from './Text';
import { space, useTheme } from './theme';

/** A round initial for a person or a voice. */
export function Avatar({ text, tone = 'acc', size = 26 }: { text: string; tone?: 'acc' | 'ok' | 'warn' | 'bad' | 'muted'; size?: number }) {
  const t = useTheme();
  const bg = { acc: t.accBg, ok: t.okBg, warn: t.warnBg, bad: t.badBg, muted: t.sunk }[tone];
  return (
    <View style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: bg, alignItems: 'center', justifyContent: 'center' }}>
      <Txt v="label" tone={tone === 'muted' ? 'muted' : tone}>{text.slice(0, 1).toUpperCase()}</Txt>
    </View>
  );
}

/** Straight quotes become curly ones, the way a typeset page has them. */
export const curl = (s: string) =>
  s.replace(/(^|[\s([{\u2014])"/g, '$1\u201c').replace(/"/g, '\u201d').replace(/(^|[\s([{\u2014])'/g, '$1\u2018').replace(/'/g, '\u2019');

/** Notes are model output in a little markdown: headings, bullets and **bold**, drawn as text only. */
export function Markdown({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let bullets: string[] = [];
  const inline = (s: string) => curl(s).split('**').map((part, i) => (i % 2 ? <Txt key={i} weight="600">{part}</Txt> : part));
  const flush = () => {
    if (!bullets.length) return;
    const items = bullets;
    blocks.push(
      <View key={`ul${blocks.length}`} style={{ gap: 4, marginBottom: space.l }}>
        {items.map((b, i) => (
          <View key={i} style={{ flexDirection: 'row', gap: 10, paddingLeft: 2 }}>
            <Txt tone="faint">•</Txt>
            <Txt v="body" style={{ flex: 1 }}>{inline(b)}</Txt>
          </View>
        ))}
      </View>);
    bullets = [];
  };
  for (const raw of (text || '').split('\n')) {
    const line = raw.trimEnd();
    if (/^\s*[-*] /.test(line)) { bullets.push(line.replace(/^\s*[-*] /, '')); continue; }
    flush();
    if (/^#+ /.test(line)) blocks.push(<Txt key={blocks.length} v="heading" style={{ marginBottom: 6 }} accessibilityRole="header">{line.replace(/^#+ /, '')}</Txt>);
    else if (line.trim()) blocks.push(<Txt key={blocks.length} v="body" style={{ marginBottom: space.m }}>{inline(line)}</Txt>);
  }
  flush();
  return <View>{blocks}</View>;
}

/** Horizontal bars for a count per name, longest first. */
export function Bars({ data, max = 8, label = (k) => k }: { data: Record<string, number>; max?: number; label?: (key: string) => string }) {
  const t = useTheme();
  const rows = Object.entries(data || {}).sort((a, b) => b[1] - a[1]).slice(0, max);
  const top = Math.max(1, ...rows.map((r) => r[1]));
  if (!rows.length) return <Txt v="small" tone="faint">None yet.</Txt>;
  return (
    <View style={{ gap: 7 }}>
      {rows.map(([k, v]) => (
        <View key={k} style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
          <Txt v="label" weight="400" tone="muted" numberOfLines={1} style={{ width: 120 }}>{label(k)}</Txt>
          <View style={{ flex: 1, height: 6, borderRadius: 3, backgroundColor: t.sunk }}>
            <View style={{ width: `${Math.max(2, (100 * v) / top)}%`, height: 6, borderRadius: 3, backgroundColor: t.muted }} />
          </View>
          <Txt v="label" weight="400" num style={{ width: 44, textAlign: 'right' }}>{v.toLocaleString()}</Txt>
        </View>
      ))}
    </View>
  );
}

/** Small labelled values side by side, wrapping on a phone. */
export function Facts({ items }: { items: { k: string; v: string }[] }) {
  const t = useTheme();
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', borderBottomWidth: 1, borderBottomColor: t.line }}>
      {items.map((f) => (
        <View key={f.k} style={{ paddingHorizontal: space.l, paddingVertical: 10, minWidth: 110, flexGrow: 1, flexBasis: 110 }}>
          <Txt v="label" weight="400" tone="faint">{f.k}</Txt>
          <Txt v="small" weight="500" num numberOfLines={2}>{f.v}</Txt>
        </View>
      ))}
    </View>
  );
}
