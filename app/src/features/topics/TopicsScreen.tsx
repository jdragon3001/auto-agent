import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useMemo, useRef } from 'react';
import { FlatList, Platform, View } from 'react-native';

import { useAction, useLoad } from '../../data/api';
import { ago, plural, stamp } from '../../data/format';
import type { Rating, Topic } from '../../data/types';
import {
  BackButton, Badge, Button, Card, DetailHeader, Empty, HStack, Icon, ListHeader, ListRow, ListSkeleton, Notice, Screen, Split, Tabs, Txt, VStack,
  space, useGutter, useListKeys, useTheme, useWide,
} from '../../ui';
import { ErrorLine, HubGate } from '../common/HubGate';

type Tab = 'open' | 'closed';

export function TopicsScreen() {
  return <HubGate><Inner /></HubGate>;
}

/** Names once each ("Alex" and "Alex Kim" are one person), the first three, then a count. */
const people = (all: string[]) => {
  const full = all.filter((n) => !all.some((o) => o !== n && o.startsWith(`${n} `)));
  return full.length > 3 ? `${full.slice(0, 3).join(', ')} +${full.length - 3}` : full.join(', ');
};

const stateName = (tp: Topic) => (tp.state === 'closed' ? 'Closed' : tp.waiting_on ? 'Waiting' : 'Active');

/** Threads of Jack's life that run across conversations, and who he's waiting on. The list and the open topic are in the URL. */
function Inner() {
  const params = useLocalSearchParams<{ id?: string; tab?: string }>();
  const tab: Tab = params.tab === 'closed' ? 'closed' : 'open';
  const wide = useWide();
  const load = useLoad(async (api) => {
    const [open, closed] = await Promise.all([api.topics('open'), api.topics('closed')]);
    return { open, closed };
  }, 'topics', 15000);
  const act = useAction();
  const rows = load.data?.[tab] ?? null;
  const chosen = params.id ? Number(params.id) : null;
  const item = rows?.find((r) => r.id === chosen) ?? null;
  const open = (id: number) => (wide ? router.setParams({ id: String(id), tab }) : router.push(`/topics/${id}?tab=${tab}`));
  const setTab = (k: Tab) => router.setParams({ tab: k, id: undefined as unknown as string });
  const back = () => (router.canGoBack() ? router.back() : router.replace(`/topics?tab=${tab}`));
  const setState = (tp: Topic, s: 'active' | 'closed') => act.run((a) => a.setTopic(tp.id, s), load.reload);
  const rateNudge = (tp: Topic, r: Exclude<Rating, null>) => act.run((a) => a.rateNudge(tp.id, tp.nudge_rating === r ? null : r), load.reload);

  return (
    <Split
      showDetail={chosen !== null}
      list={<TopicList tab={tab} setTab={setTab} counts={load.data ? { open: load.data.open.length, closed: load.data.closed.length } : null} rows={rows}
        selected={chosen} onOpen={open} error={load.error} refreshing={load.loading} onRefresh={load.reload} />}
      detail={item
        ? <TopicDetail key={`${tab}-${item.id}`} tp={item} onBack={back} error={act.error} onState={(s) => setState(item, s)} onRate={(r) => rateNudge(item, r)} />
        : chosen !== null && load.data ? <Empty text="This topic isn’t in this list any more." /> : null}
    />
  );
}

function TopicList({ tab, setTab, counts, rows, selected, onOpen, error, refreshing, onRefresh }: {
  tab: Tab; setTab: (t: Tab) => void; counts: { open: number; closed: number } | null; rows: Topic[] | null; selected: number | null;
  onOpen: (id: number) => void; error: string | null; refreshing: boolean; onRefresh: () => void;
}) {
  const t = useTheme();
  const wide = useWide();
  const g = useGutter();
  const ref = useRef<FlatList<Topic>>(null);
  const ids = useMemo(() => (rows ?? []).map((r) => r.id), [rows]);
  const move = (id: number) => {
    onOpen(id);
    const index = ids.indexOf(id);
    if (index >= 0) ref.current?.scrollToIndex({ index, viewPosition: 0.4, animated: true });
  };
  useListKeys(ids, selected, move, wide);
  const first = ids[0] ?? null;
  useEffect(() => { if (wide && selected === null && first !== null) onOpen(first); }, [wide, selected, first, onOpen]);

  return (
    <FlatList
      ref={ref}
      style={{ flex: 1, backgroundColor: t.bg }}
      data={rows ?? []}
      stickyHeaderIndices={wide ? [0] : undefined}
      keyExtractor={(r) => String(r.id)}
      onScrollToIndexFailed={(f) => ref.current?.scrollToOffset({ offset: f.averageItemLength * f.index, animated: true })}
      refreshing={Platform.OS !== 'web' ? refreshing : undefined}
      onRefresh={Platform.OS !== 'web' ? onRefresh : undefined}
      showsVerticalScrollIndicator={Platform.OS === 'web' && wide}
      ListHeaderComponent={
        <ListHeader title="Topics" flush>
          <View style={{ marginHorizontal: -g }}>
            <Tabs value={tab} onChange={setTab} inset={g} items={[
              { key: 'open', label: 'Ongoing', count: counts?.open ?? '' },
              { key: 'closed', label: 'Closed', count: counts?.closed ?? '' },
            ]} />
          </View>
          <ErrorLine error={error} />
        </ListHeader>
      }
      ListEmptyComponent={rows ? <Empty text={tab === 'open' ? 'Nothing ongoing.' : 'Nothing closed recently.'} /> : error ? undefined : <ListSkeleton rows={5} lines={4} />}
      renderItem={({ item: tp }) => (
        <ListRow title={tp.title} onPress={() => onOpen(tp.id)} selected={wide && selected === tp.id} dim={tp.state === 'closed'} testID={`topic-${tp.id}`}>
          <Txt v="small" tone="muted" numberOfLines={2}>{tp.state === 'closed' ? tp.outcome || tp.status : tp.status}</Txt>
          <HStack wrap gap={6}>
            <Badge label={stateName(tp)} tone={tp.state === 'closed' ? 'neutral' : tp.waiting_on ? 'warn' : 'ok'} />
            {tp.waiting_on ? <Txt v="label" weight="400" tone="faint" numberOfLines={1}>Waiting on {tp.waiting_on}</Txt> : null}
          </HStack>
          <Txt v="label" weight="400" tone="faint" num numberOfLines={1}>{[`Updated ${stamp(tp.updated_at)}`, plural(tp.threads.length, 'conversation')].join(' · ')}</Txt>
        </ListRow>
      )}
    />
  );
}

function TopicDetail({ tp, onBack, error, onState, onRate }: {
  tp: Topic; onBack: () => void; error: string | null; onState: (s: 'active' | 'closed') => void; onRate: (r: 'want' | 'dont_want') => void;
}) {
  const t = useTheme();
  const wide = useWide();
  const closed = tp.state === 'closed';
  const meta = [`Updated ${stamp(tp.updated_at)}`, people(tp.people), plural(tp.threads.length, 'conversation')].filter(Boolean).join(' · ');
  return (
    <Screen pad={false} maxWidth={4000}>
      <DetailHeader back={<BackButton label="Topics" onPress={onBack} />} title={tp.title} meta={meta}
        right={closed ? <Button variant="quiet" icon="rotate-ccw" label="Reopen" onPress={() => onState('active')} /> : <Button variant="quiet" icon="check" label="Close topic" onPress={() => onState('closed')} />}>
        <HStack wrap gap={6}><Badge label={stateName(tp)} tone={closed ? 'neutral' : tp.waiting_on ? 'warn' : 'ok'} /></HStack>
      </DetailHeader>
      <View style={{ paddingHorizontal: wide ? 28 : 16, maxWidth: 788, width: '100%', gap: space.l }}>
        <ErrorLine error={error} />
        {closed && tp.outcome ? <Card><Txt>{tp.outcome}</Txt></Card> : null}
        <VStack gap={space.s}>
          <Txt v="label" tone="faint" accessibilityRole="header">Where it stands</Txt>
          <Txt v="bodyL">{tp.status || 'No update yet.'}</Txt>
        </VStack>
        {tp.waiting_on ? (
          <HStack gap={6}><Icon name="clock" size={14} tone="warn" /><Txt v="small" tone="warn" style={{ flex: 1 }}>Waiting on {tp.waiting_on}{tp.waiting_since ? ` · ${ago(tp.waiting_since)}` : ''}</Txt></HStack>
        ) : null}
        {tp.nudge_due ? (
          <Notice tone="acc" text={`Suggested follow-up: ${tp.nudge_action}`} action={
            <HStack gap={6}>
              <Button size="s" icon="thumbs-up" a11yLabel="Want this follow-up" variant={tp.nudge_rating === 'want' ? 'good' : 'secondary'} onPress={() => onRate('want')} />
              <Button size="s" icon="thumbs-down" a11yLabel="Don’t want this follow-up" variant={tp.nudge_rating === 'dont_want' ? 'bad' : 'secondary'} onPress={() => onRate('dont_want')} />
            </HStack>} />
        ) : null}
        {tp.actions.length ? (
          <VStack gap={space.s}>
            <Txt v="label" tone="faint" accessibilityRole="header">Actions from this topic</Txt>
            <Card pad={false}>
              {tp.actions.map((a, i) => (
                <View key={i} style={{ flexDirection: 'row', alignItems: 'flex-start', gap: space.m, padding: space.m, borderBottomWidth: i === tp.actions.length - 1 ? 0 : 1, borderBottomColor: t.line }}>
                  <Txt v="small" tone={a.status === 'open' ? 'text' : 'muted'} style={{ flex: 1 }}>{a.action_summary || a.title}</Txt>
                  <Txt v="label" weight="400" tone={a.status === 'done' ? 'ok' : 'faint'}>{a.status === 'open' ? 'Open' : a.status === 'done' ? 'Done' : 'Dismissed'}</Txt>
                </View>
              ))}
            </Card>
          </VStack>
        ) : null}
      </View>
    </Screen>
  );
}
