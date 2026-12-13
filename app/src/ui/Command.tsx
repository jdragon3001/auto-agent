import { createContext, ReactNode, useCallback, useContext, useMemo, useState } from 'react';
import { Platform, Pressable, ScrollView, View } from 'react-native';

import { Field } from './Field';
import { Icon, IconName } from './Icon';
import { useCommandKey } from './Keys';
import { useSidebar } from './Layout';
import { fade } from './List';
import { Sheet } from './Overlay';
import { Txt } from './Text';
import { space, useTheme } from './theme';

export type Command = { id: string; label: string; icon: IconName; hint?: string; run: () => void };

const Ctx = createContext<{ open: () => void }>({ open: () => {} });
export const useCommandBar = () => useContext(Ctx);

/**
 * The ⌘K command bar. Screens and the shell hand it a list of commands; typing filters them,
 * and a typed phrase can also be sent on as a search of any screen that takes one.
 */
export function CommandProvider({ commands, searches, children }: {
  commands: Command[]; searches: { id: string; label: string; icon: IconName; run: (q: string) => void }[]; children: ReactNode;
}) {
  const t = useTheme();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [at, setAt] = useState(0);
  const keyboard = useSidebar() && Platform.OS === 'web';
  const show = useCallback(() => { setQ(''); setAt(0); setOpen(true); }, []);
  useCommandKey(() => (open ? setOpen(false) : show()));
  const needle = q.trim().toLowerCase();
  const rows = useMemo(() => {
    const hits = commands.filter((c) => !needle || c.label.toLowerCase().includes(needle));
    const found: Command[] = needle ? searches.map((s) => ({ id: s.id, label: `${s.label} “${q.trim()}”`, icon: s.icon, run: () => s.run(q.trim()) })) : [];
    return [...hits, ...found];
  }, [commands, searches, needle, q]);
  const pick = (c?: Command) => { if (!c) return; setOpen(false); c.run(); };
  const key = (k: string) => {
    if (k === 'ArrowDown') setAt((i) => Math.min(rows.length - 1, i + 1));
    else if (k === 'ArrowUp') setAt((i) => Math.max(0, i - 1));
    else if (k === 'Escape') setOpen(false);
  };
  return (
    <Ctx.Provider value={useMemo(() => ({ open: show }), [show])}>
      {children}
      <Sheet open={open} onClose={() => setOpen(false)}>
        <View style={{ padding: space.m, borderBottomWidth: 1, borderBottomColor: t.line }}>
          <Field autoFocus value={q} onChangeText={(x) => { setQ(x); setAt(0); }} placeholder="Go to a screen, or search…" autoCorrect={false}
            onKeyPress={(e) => key(e.nativeEvent.key)} onSubmitEditing={() => pick(rows[at])} accessibilityLabel="Command bar" />
        </View>
        <ScrollView keyboardShouldPersistTaps="handled" accessibilityRole="menu">
          {rows.map((c, i) => (
            <Pressable key={c.id} onPress={() => pick(c)} accessibilityRole="menuitem"
              style={(s) => [{ flexDirection: 'row', alignItems: 'center', gap: space.m, minHeight: 44, paddingHorizontal: space.l, backgroundColor: i === at || (s as { hovered?: boolean }).hovered ? t.hover : 'transparent' }, fade]}>
              <Icon name={c.icon} size={15} />
              <Txt style={{ flex: 1 }} numberOfLines={1}>{c.label}</Txt>
              {c.hint ? <Txt v="label" weight="400" tone="faint">{c.hint}</Txt> : null}
            </Pressable>
          ))}
          {!rows.length ? <Txt v="small" tone="faint" style={{ padding: space.l }}>Nothing matches.</Txt> : null}
        </ScrollView>
        {keyboard ? (
          <View style={{ paddingHorizontal: space.l, paddingVertical: space.s, borderTopWidth: 1, borderTopColor: t.line }}>
            <Txt v="label" weight="400" tone="faint">↑ ↓ move · ↵ open · esc close · J / K move through any list</Txt>
          </View>
        ) : null}
      </Sheet>
    </Ctx.Provider>
  );
}
