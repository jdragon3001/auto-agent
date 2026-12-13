import { useMemo, useRef, useState } from 'react';
import { FlatList, Platform } from 'react-native';

import { clock, dayName, minutes, plural } from '../../data/format';
import type { ConversationRow } from '../../data/types';
import { Badge, Dot, Empty, Field, GroupHeader, HStack, Icon, ListHeader, ListRow, ListSkeleton, Txt, useListKeys, useTheme, useWide } from '../../ui';
import { ErrorLine } from '../common/HubGate';
import { LiveLength, LiveConv } from './live';
import { isDictation, isQuiet, mediumOf, withWhom, stateLabel, stateTone, titleOf } from './status';

type Item = { kind: 'day'; day: string } | { kind: 'conv'; c: ConversationRow; live?: LiveConv };

export function ConversationList({ rows, live, error, selected, onOpen, refreshing, onRefresh, initialQ }: {
  rows: ConversationRow[] | null; live: LiveConv[]; error: string | null; selected: number | null; onOpen: (id: number) => void;
  refreshing: boolean; onRefresh: () => void; initialQ: string;
}) {
  const t = useTheme();
  const wide = useWide();
  const ref = useRef<FlatList<Item>>(null);
  const [q, setQ] = useState(initialQ);
  const items = useMemo(() => {
    const out: Item[] = [];
    let day = '';
    const liveBy = new Map(live.map((l) => [l.id, l]));
    // What is happening now sits first, whatever time it started.
    const all = [...(rows ?? [])].sort((a, b) => Number(liveBy.has(b.id)) - Number(liveBy.has(a.id)));
    for (const c of all) {
      if (q && ![titleOf(c), c.notes?.summary, c.label, ...(c.notes?.people ?? [])].join(' ').toLowerCase().includes(q.toLowerCase())) continue;
      const l = liveBy.get(c.id);
      const d = l ? 'Now' : dayName(c.start_ts);
      if (d !== day) out.push({ kind: 'day', day: (day = d) });
      out.push({ kind: 'conv', c, live: l });
    }
    return out;
  }, [rows, live, q]);
  const ids = useMemo(() => items.flatMap((i) => (i.kind === 'conv' ? [i.c.id] : [])), [items]);
  const move = (id: number) => {
    onOpen(id);
    const index = items.findIndex((i) => i.kind === 'conv' && i.c.id === id);
    if (index >= 0) ref.current?.scrollToIndex({ index, viewPosition: 0.4, animated: true });
  };
  useListKeys(ids, selected, move, wide);
  const today = (rows ?? []).filter((c) => dayName(c.start_ts) === 'Today').length;

  return (
    <FlatList
      ref={ref}
      style={{ flex: 1, backgroundColor: t.bg }}
      data={items}
      stickyHeaderIndices={wide ? [0] : undefined}
      keyExtractor={(it) => (it.kind === 'day' ? `d-${it.day}` : `c-${it.c.id}`)}
      onScrollToIndexFailed={(f) => ref.current?.scrollToOffset({ offset: f.averageItemLength * f.index, animated: true })}
      refreshing={Platform.OS !== 'web' ? refreshing : undefined}
      onRefresh={Platform.OS !== 'web' ? onRefresh : undefined}
      showsVerticalScrollIndicator={Platform.OS === 'web' && wide}
      ListHeaderComponent={
        <ListHeader title="Conversations" subtitle={rows ? `${today}${today === rows.length && rows.length >= 100 ? '+' : ''} today` : undefined}>
          <Field value={q} onChangeText={setQ} placeholder="Search conversations" autoCorrect={false} />
          <ErrorLine error={error} />
        </ListHeader>
      }
      ListEmptyComponent={rows ? <Empty text={q ? 'Nothing matches.' : 'No conversations yet. They appear as soon as anyone speaks.'} /> : error ? undefined : <ListSkeleton />}
      renderItem={({ item }) =>
        item.kind === 'day' ? (
          <GroupHeader title={item.day} />
        ) : (
          <ConversationRowView c={item.c} live={item.live} selected={wide && selected === item.c.id} onPress={() => onOpen(item.c.id)} />
        )
      }
    />
  );
}

function ConversationRowView({ c, live, selected, onPress }: { c: ConversationRow; live?: LiveConv; selected: boolean; onPress: () => void }) {
  const n = c.notes;
  const m = mediumOf(c);
  const who = withWhom(c, n?.people);
  return (
    <ListRow title={live && !c.notes?.title && !c.title ? 'Listening…' : titleOf(c)} onPress={onPress} selected={selected} dim={isQuiet(c) && !live} a11yLabel={`${live ? 'Live, ' : ''}${titleOf(c)}, ${clock(c.start_ts)}`} testID={`conv-${c.id}`}
      lead={live ? <Dot on tone={live.state === 'live' ? 'ok' : 'warn'} /> : undefined}
      trail={live ? <Txt v="label" weight="600" tone={live.state === 'live' ? 'ok' : 'warn'} num testID="live-tag"><LiveLength c={live} /></Txt> : clock(c.start_ts)}>
      {n?.summary ? <Txt v="small" tone="muted" numberOfLines={2}>{n.summary}</Txt> : null}
      {c.continues ? <Txt v="label" weight="400" tone="faint" numberOfLines={1}>Continues “{c.continues.title}” from {clock(c.continues.start_ts)}</Txt> : null}
      <HStack wrap gap={6}>
        <Badge label={m.name} icon={m.icon} tone="acc" />
        {!live && (c.state !== 'noted' || c.stale) && !(c.state === 'short' && isDictation(c)) ? <Badge label={stateLabel(c) + (c.stale ? ' · out of date' : '')} tone={stateTone(c)} /> : null}
        {n && n.kind !== 'conversation' ? <Badge label={n.kind} /> : null}
        {n?.grade ? <Icon name={n.grade.verdict === 'good' ? 'thumbs-up' : 'thumbs-down'} size={12} tone={n.grade.verdict === 'good' ? 'ok' : 'bad'} /> : null}
      </HStack>
      <Txt v="label" weight="400" tone="faint" num numberOfLines={2}>{[who, `${minutes(c.start_ts, c.end_ts)} min`, plural(c.words, 'word'), c.n_actions ? plural(c.n_actions, 'action') : ''].filter(Boolean).join(' · ')}</Txt>
    </ListRow>
  );
}
