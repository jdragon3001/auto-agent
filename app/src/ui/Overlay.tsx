import { ReactNode, useState } from 'react';
import { Modal, Pressable, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useTouch } from './Button';
import { Option } from './Choice';
import { Icon } from './Icon';
import { useWide } from './Layout';
import { fade } from './List';
import { Txt } from './Text';
import { radius, space, useTheme } from './theme';

/** A panel over the page: centred near the top on a wide screen, a bottom sheet on a phone. */
export function Sheet({ open, onClose, children }: { open: boolean; onClose: () => void; children: ReactNode }) {
  const t = useTheme();
  const wide = useWide();
  const bottom = useSafeAreaInsets().bottom;
  return (
    <Modal visible={open} transparent animationType="fade" onRequestClose={onClose}>
      <Pressable onPress={onClose} accessibilityLabel="Close" style={{ flex: 1, backgroundColor: t.scrim, justifyContent: wide ? 'flex-start' : 'flex-end', alignItems: 'center', paddingTop: wide ? 88 : 0 }}>
        <Pressable onPress={() => {}} accessible={false}
          style={{ width: '100%', maxWidth: 560, maxHeight: '78%', backgroundColor: t.panel, borderColor: t.line, borderWidth: 1, overflow: 'hidden', paddingBottom: wide ? 0 : bottom,
            borderRadius: wide ? radius.xl : 0, borderTopLeftRadius: radius.xl, borderTopRightRadius: radius.xl }}>
          {children}
        </Pressable>
      </Pressable>
    </Modal>
  );
}

/** A list of choices inside a Sheet: one tap picks and closes. */
export function OptionList<K extends string>({ items, value, onPick }: { items: Option<K>[]; value: K; onPick: (k: K) => void }) {
  const t = useTheme();
  return (
    <ScrollView keyboardShouldPersistTaps="handled">
      {items.map((it) => (
        <Pressable key={it.key} onPress={() => onPick(it.key)} accessibilityRole="button" accessibilityState={{ selected: it.key === value }}
          style={(s) => [{ flexDirection: 'row', alignItems: 'center', gap: space.m, minHeight: 44, paddingHorizontal: space.l, backgroundColor: (s as { hovered?: boolean }).hovered || s.pressed ? t.hover : 'transparent' }, fade]}>
          <Txt style={{ flex: 1 }} numberOfLines={2}>{it.label}</Txt>
          {it.count !== undefined ? <Txt v="label" weight="400" tone="faint" num>{String(it.count)}</Txt> : null}
          <View style={{ width: 16 }}>{it.key === value ? <Icon name="check" size={15} tone="acc" /> : null}</View>
        </Pressable>
      ))}
    </ScrollView>
  );
}

/** A compact dropdown: "Project  All ▾". The choices open in a Sheet, so a long list never spills off screen. */
export function Select<K extends string>({ label, items, value, onChange }: { label: string; items: Option<K>[]; value: K; onChange: (k: K) => void }) {
  const t = useTheme();
  const touch = useTouch();
  const [open, setOpen] = useState(false);
  const current = items.find((i) => i.key === value)?.label ?? '';
  return (
    <>
      <Pressable onPress={() => setOpen(true)} accessibilityRole="button" accessibilityLabel={`${label}: ${current}`}
        style={(s) => [{ minHeight: touch ? 36 : 28, maxWidth: '100%', flexShrink: 1, flexDirection: 'row', alignItems: 'center', gap: 5, paddingHorizontal: 9, borderRadius: 7, borderWidth: 1, borderColor: t.line, backgroundColor: (s as { hovered?: boolean }).hovered ? t.hover : t.panel }, fade]}>
        <Txt v="small" tone="faint">{label}</Txt>
        <Txt v="small" weight="500" numberOfLines={1} style={{ flexShrink: 1 }}>{current}</Txt>
        <Icon name="chevron-down" size={13} tone="faint" />
      </Pressable>
      <Sheet open={open} onClose={() => setOpen(false)}>
        <View style={{ paddingHorizontal: space.l, paddingVertical: space.m, borderBottomWidth: 1, borderBottomColor: t.line }}><Txt v="label" tone="faint">{label}</Txt></View>
        <OptionList items={items} value={value} onPick={(k) => { setOpen(false); onChange(k); }} />
      </Sheet>
    </>
  );
}
