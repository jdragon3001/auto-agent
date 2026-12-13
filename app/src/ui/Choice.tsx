import { Pressable, ScrollView, View } from 'react-native';

import { useTouch } from './Button';
import { Txt } from './Text';
import { space, useTheme } from './theme';

export type Option<K extends string> = { key: K; label: string; count?: number | string };

/** Tabs under a header: switch between views of one thing. */
export function Tabs<K extends string>({ items, value, onChange, inset = space.xl }: { items: Option<K>[]; value: K; onChange: (k: K) => void; inset?: number }) {
  const t = useTheme();
  const touch = useTouch();
  return (
    <View style={{ borderBottomWidth: 1, borderBottomColor: t.line }}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={{ paddingHorizontal: inset, gap: space.m }} accessibilityRole="tablist">
        {items.map((it) => {
          const on = it.key === value;
          return (
            <Pressable key={it.key} onPress={() => onChange(it.key)} accessibilityRole="tab" accessibilityState={{ selected: on }}
              style={{ paddingVertical: 10, minHeight: touch ? 44 : undefined, justifyContent: 'center', borderBottomWidth: 2, borderBottomColor: on ? t.text : 'transparent', flexDirection: 'row', gap: 5 }}>
              <Txt v="small" weight="500" tone={on ? 'text' : 'muted'}>{it.label}</Txt>
              {it.count !== undefined ? <Txt v="small" tone="faint" num>{String(it.count)}</Txt> : null}
            </Pressable>
          );
        })}
      </ScrollView>
    </View>
  );
}

/** A small set of mutually exclusive choices, side by side. */
export function Segmented<K extends string>({ items, value, onChange, a11yLabel }: { items: Option<K>[]; value: K; onChange: (k: K) => void; a11yLabel?: string }) {
  const t = useTheme();
  const touch = useTouch();
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={a11yLabel} style={{ flexDirection: 'row', backgroundColor: t.sunk, borderRadius: 8, padding: 2, gap: 2, alignSelf: 'stretch' }}>
      {items.map((it) => {
        const on = it.key === value;
        return (
          <Pressable key={it.key} onPress={() => onChange(it.key)} accessibilityRole="radio" accessibilityState={{ checked: on }}
            style={{ flexGrow: 1, flexShrink: 1, flexBasis: 'auto', minHeight: touch ? 36 : 30, borderRadius: 6, alignItems: 'center', justifyContent: 'center', flexDirection: 'row', gap: 4, paddingHorizontal: 6,
              backgroundColor: on ? t.panel : 'transparent', shadowColor: t.shadow, shadowOpacity: on ? 0.12 : 0, shadowRadius: 2, shadowOffset: { width: 0, height: 1 } }}>
            <Txt v="small" weight="500" tone={on ? 'text' : 'muted'} numberOfLines={1}>{it.label}</Txt>
            {it.count !== undefined ? <Txt v="small" tone="faint" num>{String(it.count)}</Txt> : null}
          </Pressable>
        );
      })}
    </View>
  );
}

/** Filter chips: pick one of many, wrapping onto more lines. */
export function Chips<K extends string>({ items, value, onChange }: { items: Option<K>[]; value: K; onChange: (k: K) => void }) {
  const t = useTheme();
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
      {items.map((it) => {
        const on = it.key === value;
        return (
          <Pressable key={it.key} onPress={() => onChange(it.key)} accessibilityRole="button" accessibilityState={{ selected: on }}
            style={{ minHeight: 26, paddingHorizontal: 9, borderRadius: 6, justifyContent: 'center', borderWidth: 1,
              borderColor: on ? 'transparent' : t.line, backgroundColor: on ? t.accBg : t.panel }}>
            <Txt v="label" weight="500" tone={on ? 'acc' : 'muted'}>{it.label}</Txt>
          </Pressable>
        );
      })}
    </View>
  );
}
