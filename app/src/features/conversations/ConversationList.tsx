import { useMemo, useState } from 'react';
import { FlatList, Platform, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { clock, dayName, minutes, plural } from '../../data/format';
import type { ConversationRow } from '../../data/types';
import { Badge, Empty, Field, HStack, Icon, Row, Txt, space, useTheme, useWide } from '../../ui';
import { ErrorLine } from '../common/HubGate';
import { isDictation, isQuiet, mediumOf, withWhom, stateLabel, stateTone, titleOf } from './status';

type Item = { kind: 'day'; day: string } | { kind: 'conv'; c: ConversationRow };

export function ConversationList({ rows, error, selected, onOpen, refreshing, onRefresh }: {
  rows: ConversationRow[] | null; error: string | null; selected: number | null; onOpen: (id: number) => void;
  refreshing: boolean; onRefresh: () => void;
}) {
  const t = useTheme();
  const wide = useWide();
  const top = useSafeAreaInsets().top;
  const [q, setQ] = useState('');
  const items = useMemo(() => {
    const out: Item[] = [];
    let day = '';
    for (const c of rows ?? []) {
      if (q && !JSON.stringify(c).toLowerCase().includes(q.toLowerCase())) continue;
      const d = dayName(c.start_ts);
      if (d !== day) out.push({ kind: 'day', day: (day = d) });
      out.push({ kind: 'conv', c });
    }
    return out;
  }, [rows, q]);
  const today = (rows ?? []).filter((c) => dayName(c.start_ts) === 'Today').length;

  return (
    <FlatList
      style={{ flex: 1, backgroundColor: t.bg }}
      data={items}
      keyExtractor={(it) => (it.kind === 'day' ? `d-${it.day}` : `c-${it.c.id}`)}
      refreshing={Platform.OS !== 'web' ? refreshing : undefined}
      onRefresh={Platform.OS !== 'web' ? onRefresh : undefined}
      showsVerticalScrollIndicator={Platform.OS === 'web' && wide}
      ListHeaderComponent={
        <View style={{ paddingHorizontal: wide ? 18 : 16, paddingTop: (Platform.OS === 'web' ? 0 : top) + (wide ? 18 : 12), paddingBottom: space.m, gap: space.m }}>
          <HStack align="baseline">
            <Txt v={wide ? 'heading' : 'display'} accessibilityRole="header">Conversations</Txt>
            {rows ? <Txt v="small" tone="faint" num>{today}{today === rows.length && rows.length >= 100 ? '+' : ''} today</Txt> : null}
          </HStack>
          <Field value={q} onChangeText={setQ} placeholder="Search conversations" autoCorrect={false} />
          <ErrorLine error={error} />
        </View>
      }
      ListEmptyComponent={rows ? <Empty text={q ? 'Nothing matches.' : 'No conversations yet. They appear as soon as anyone speaks.'} /> : error ? undefined : <Empty text="Loading…" />}
      renderItem={({ item }) =>
        item.kind === 'day' ? (
          <View style={{ paddingHorizontal: wide ? 18 : 16, paddingTop: 14, paddingBottom: 6, borderBottomWidth: 1, borderBottomColor: t.line }}>
            <Txt v="label" tone="faint">{item.day}</Txt>
          </View>
        ) : (
          <ConversationRowView c={item.c} selected={wide && selected === item.c.id} onPress={() => onOpen(item.c.id)} />
        )
      }
    />
  );
}

function ConversationRowView({ c, selected, onPress }: { c: ConversationRow; selected: boolean; onPress: () => void }) {
  const n = c.notes;
  const m = mediumOf(c);
  const who = withWhom(c, n?.people);
  return (
    <Row onPress={onPress} selected={selected} dim={isQuiet(c)} a11yLabel={`${titleOf(c)}, ${clock(c.start_ts)}`} testID={`conv-${c.id}`}>
      <HStack align="baseline" gap={10}>
        <Txt weight="600" numberOfLines={1} style={{ flex: 1 }}>{titleOf(c)}</Txt>
        <Txt v="label" weight="400" tone="faint" num>{clock(c.start_ts)}</Txt>
      </HStack>
      {n?.summary ? <Txt v="small" tone="muted" numberOfLines={2} style={{ marginTop: 2 }}>{n.summary}</Txt> : null}
      {c.continues ? <Txt v="label" weight="400" tone="faint" numberOfLines={1} style={{ marginTop: 4 }}>Continues “{c.continues.title}” from {clock(c.continues.start_ts)}</Txt> : null}
      <HStack wrap gap={6} style={{ marginTop: 8 }}>
        <Badge label={m.name} icon={m.icon} tone="acc" />
        {who ? <Txt v="label" weight="500" tone="muted" numberOfLines={1} style={{ flexShrink: 1 }}>{who}</Txt> : null}
        {(c.state !== 'noted' || c.stale) && !(c.state === 'short' && isDictation(c)) ? <Badge label={stateLabel(c) + (c.stale ? ' · out of date' : '')} tone={stateTone(c)} /> : null}
        {n && n.kind !== 'conversation' ? <Badge label={n.kind} /> : null}
        <Txt v="label" weight="400" tone="faint" num>{minutes(c.start_ts, c.end_ts)} min · {plural(c.words, 'word')}</Txt>
        {c.n_actions ? <Txt v="label" weight="400" tone="faint">· {plural(c.n_actions, 'action')}</Txt> : null}
        {n?.grade ? <Icon name={n.grade.verdict === 'good' ? 'thumbs-up' : 'thumbs-down'} size={12} tone={n.grade.verdict === 'good' ? 'ok' : 'bad'} /> : null}
      </HStack>
    </Row>
  );
}
