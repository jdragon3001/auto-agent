import { router, useLocalSearchParams } from 'expo-router';
import { useMemo, useState } from 'react';
import { FlatList, Platform, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { useLoad } from '../../data/api';
import { kindName, stamp } from '../../data/format';
import type { Detection, Task } from '../../data/types';
import { Badge, Button, Chips, Empty, Field, HStack, Notice, Row, Segmented, Split, Txt, space, useTheme, useWide } from '../../ui';
import { ErrorLine, HubGate } from '../common/HubGate';
import { ActionDetail } from './ActionDetail';

export type ActionsTab = 'open' | 'done' | 'dismissed' | 'noticed';
const TABS: ActionsTab[] = ['open', 'done', 'dismissed', 'noticed'];
const CONF = ['0', '0.3', '0.5', '0.7'] as const;
type Conf = (typeof CONF)[number];

export function ActionsScreen() {
  return <HubGate><Inner /></HubGate>;
}

/** Actions: what the AI would have done, in four lists. The list and the open item are in the URL. */
function Inner() {
  const params = useLocalSearchParams<{ id?: string; tab?: string }>();
  const tab: ActionsTab = TABS.includes(params.tab as ActionsTab) ? (params.tab as ActionsTab) : 'open';
  const wide = useWide();
  const [conf, setConf] = useState<Conf>('0.5');
  const lists = useLoad(async (api) => {
    const [open, done, dismissed, catalog] = await Promise.all([api.tasks('open'), api.tasks('done'), api.tasks('dismissed'), api.catalog()]);
    return { open, done, dismissed, catalog };
  }, 'lists', 15000);
  const noticed = useLoad((api) => (tab === 'noticed' ? api.detections(Number(conf)) : Promise.resolve([] as Detection[])), `noticed-${tab}-${conf}`);
  const reload = () => { lists.reload(); if (tab === 'noticed') noticed.reload(); };

  const chosen = params.id ? Number(params.id) : null;
  const rows: (Task | Detection)[] = tab === 'noticed' ? noticed.data ?? [] : lists.data?.[tab] ?? [];
  const shown = chosen ?? (wide ? rows[0]?.id ?? null : null);
  const item = rows.find((r) => r.id === shown) ?? null;
  const open = (id: number) => (wide ? router.setParams({ id: String(id), tab }) : router.push(`/actions/${id}?tab=${tab}`));
  const setTab = (k: ActionsTab) => router.setParams({ tab: k, id: undefined as unknown as string });
  const back = () => (router.canGoBack() ? router.back() : router.replace(`/actions?tab=${tab}`));

  return (
    <Split
      showDetail={chosen !== null}
      list={<ActionList tab={tab} setTab={setTab} lists={lists.data} rows={rows} selected={shown} onOpen={open}
        conf={conf} setConf={setConf} error={lists.error || noticed.error} refreshing={lists.loading} onRefresh={reload} />}
      detail={item ? <ActionDetail key={`${tab}-${item.id}`} tab={tab} item={item} onBack={back} onChange={reload} />
        : chosen !== null && (lists.data || noticed.data) ? <Empty text="This action isn’t in this list any more." /> : null}
    />
  );
}

function ActionList({ tab, setTab, lists, rows, selected, onOpen, conf, setConf, error, refreshing, onRefresh }: {
  tab: ActionsTab; setTab: (t: ActionsTab) => void; lists: { open: Task[]; done: Task[]; dismissed: Task[]; catalog: { type: string; name: string; status: string }[] } | null;
  rows: (Task | Detection)[]; selected: number | null; onOpen: (id: number) => void; conf: Conf; setConf: (c: Conf) => void;
  error: string | null; refreshing: boolean; onRefresh: () => void;
}) {
  const t = useTheme();
  const wide = useWide();
  const top = useSafeAreaInsets().top;
  const [q, setQ] = useState('');
  const [area, setArea] = useState('');
  const areas = useMemo(() => {
    const names = new Set<string>();
    lists?.catalog.filter((e) => e.type === 'area' && e.status !== 'rejected').forEach((e) => names.add(e.name));
    lists?.open.forEach((x) => x.area && names.add(x.area));
    return [...names];
  }, [lists]);
  const proposed = lists?.catalog.filter((e) => e.status === 'proposed').length ?? 0;
  const shownRows = rows.filter((r) => (!q || JSON.stringify(r).toLowerCase().includes(q.toLowerCase()))
    && (tab === 'noticed' || !area || ((r as Task).area || '') === area));
  const pad = wide ? 18 : 16;

  return (
    <FlatList
      style={{ flex: 1, backgroundColor: t.bg }}
      data={shownRows}
      keyExtractor={(r) => String(r.id)}
      refreshing={Platform.OS !== 'web' ? refreshing : undefined}
      onRefresh={Platform.OS !== 'web' ? onRefresh : undefined}
      showsVerticalScrollIndicator={Platform.OS === 'web' && wide}
      ListHeaderComponent={
        <View style={{ paddingHorizontal: pad, paddingTop: (Platform.OS === 'web' ? 0 : top) + (wide ? 18 : 12), paddingBottom: space.m, gap: space.m, borderBottomWidth: 1, borderBottomColor: t.line }}>
          <View>
            <Txt v={wide ? 'heading' : 'display'} accessibilityRole="header">Actions</Txt>
            <Txt v="small" tone="muted">Would you want the AI to do these?</Txt>
          </View>
          <Segmented a11yLabel="Which actions" value={tab} onChange={setTab} items={[
            { key: 'open', label: 'Open', count: lists?.open.length ?? '' },
            { key: 'done', label: 'Done', count: lists?.done.length ?? '' },
            { key: 'dismissed', label: 'Dismissed', count: lists?.dismissed.length ?? '' },
            { key: 'noticed', label: 'Noticed' },
          ]} />
          {tab === 'noticed' ? (
            <View style={{ gap: 6 }}>
              <Txt v="label" weight="400" tone="muted">Things the AI noticed but didn’t make into an action. Lowest confidence shown:</Txt>
              <Segmented a11yLabel="Lowest confidence shown" value={conf} onChange={setConf} items={CONF.map((c) => ({ key: c, label: c }))} />
            </View>
          ) : (
            <Chips value={area} onChange={setArea} items={[{ key: '', label: 'All areas' }, ...areas.map((a) => ({ key: a, label: a }))]} />
          )}
          {proposed && tab === 'open' ? (
            <Notice text={`The AI suggested ${proposed} new kind${proposed > 1 ? 's' : ''} or area${proposed > 1 ? 's' : ''} for you to review.`}
              action={<Button size="s" variant="quiet" label="Review" onPress={() => router.navigate('/settings')} />} />
          ) : null}
          <Field value={q} onChangeText={setQ} placeholder="Search actions" autoCorrect={false} />
          <ErrorLine error={error} />
        </View>
      }
      ListEmptyComponent={lists ? <Empty text="Nothing here." /> : error ? undefined : <Empty text="Loading…" />}
      renderItem={({ item }) => <ActionRowView tab={tab} r={item} selected={wide && selected === item.id} onPress={() => onOpen(item.id)} />}
    />
  );
}

function ActionRowView({ tab, r, selected, onPress }: { tab: ActionsTab; r: Task | Detection; selected: boolean; onPress: () => void }) {
  if (tab === 'noticed') {
    const d = r as Detection;
    return (
      <Row onPress={onPress} selected={selected} dim={d.data.confidence < 0.5}>
        <HStack wrap gap={6} style={{ marginBottom: 6 }}><Badge label={kindName(d.data.action)} tone="acc" /><Badge label={d.source} /></HStack>
        <Txt weight="500">{d.data.interpreted_intent}</Txt>
        <Txt v="label" weight="400" tone="faint" style={{ marginTop: 4 }} num>{[d.thread_name, stamp(d.event_ts), `confidence ${d.data.confidence.toFixed(2)}`].filter(Boolean).join(' · ')}</Txt>
      </Row>
    );
  }
  const x = r as Task;
  const from = tab === 'done' ? `Done ${stamp(x.resolved_at)} by ${x.resolved_by === 'user' ? 'you' : x.resolved_by}` : [x.thread_name, stamp(x.created_at)].filter(Boolean).join(' · ');
  return (
    <Row onPress={onPress} selected={selected} dim={tab === 'dismissed'} testID={`task-${x.id}`}>
      <HStack wrap gap={6} style={{ marginBottom: 6 }}>
        <Badge label={kindName(x.action) || '?'} tone="acc" />
        {x.area ? <Badge label={x.area} /> : null}
        {x.owner && x.owner !== 'me' ? <Badge label={`Owed by ${x.owner}`} tone="warn" /> : null}
        {x.rating ? <Badge label={x.rating === 'want' ? 'You want this' : 'You don’t want this'} tone={x.rating === 'want' ? 'ok' : 'bad'} /> : null}
      </HStack>
      <Txt weight="500">{tab === 'done' ? x.outcome || x.action_summary || x.title : x.action_summary || x.title}</Txt>
      <Txt v="label" weight="400" tone="faint" style={{ marginTop: 4 }}>{from}</Txt>
    </Row>
  );
}
