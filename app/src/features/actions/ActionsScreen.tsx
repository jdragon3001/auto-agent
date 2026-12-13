import { router, useLocalSearchParams } from 'expo-router';
import { useEffect, useMemo, useRef, useState } from 'react';
import { FlatList, Platform, View } from 'react-native';

import { useLoad } from '../../data/api';
import { dueLabel, ideaTags, isoDay, kindName, plural, stamp } from '../../data/format';
import type { Detection, Due, Ideas, Task } from '../../data/types';
import { Badge, Button, Empty, Field, GroupHeader, HStack, Icon, IconName, ListHeader, ListSkeleton, ListRow, Notice, Segmented, Select, Split, Tabs, Txt, useGutter, useListKeys, useTheme, useWide } from '../../ui';
import { sourceName, sureness } from '../../data/words';
import { ErrorLine, HubGate } from '../common/HubGate';
import { syncReminders } from '../notifications/reminders';
import { ActionDetail } from './ActionDetail';

export type ActionsTab = 'open' | 'done' | 'dismissed' | 'noticed';
const TABS: ActionsTab[] = ['open', 'done', 'dismissed', 'noticed'];
const CONF = ['0', '0.3', '0.5', '0.7'] as const;
const CONF_LABEL: Record<(typeof CONF)[number], string> = { '0': 'Any', '0.3': 'Maybe', '0.5': 'Likely', '0.7': 'Sure' };
type Conf = (typeof CONF)[number];

export function ActionsScreen() {
  return <HubGate><Inner /></HubGate>;
}

/** Actions: what the AI would have done, in four lists. The list and the open item are in the URL. */
function Inner() {
  const params = useLocalSearchParams<{ id?: string; tab?: string; q?: string }>();
  const tab: ActionsTab = TABS.includes(params.tab as ActionsTab) ? (params.tab as ActionsTab) : 'open';
  const wide = useWide();
  const [conf, setConf] = useState<Conf>('0.5');
  const lists = useLoad(async (api) => {
    const [open, done, dismissed, catalog, due, ideas] = await Promise.all([api.tasks('open'), api.tasks('done'), api.tasks('dismissed'), api.catalog(), api.due(isoDay()), api.ideas()]);
    return { open, done, dismissed, catalog, due, ideas };
  }, 'lists', 15000);
  const noticed = useLoad((api) => (tab === 'noticed' ? api.detections(Number(conf)) : Promise.resolve([] as Detection[])), `noticed-${tab}-${conf}`);
  const reload = () => { lists.reload(); syncReminders(); if (tab === 'noticed') noticed.reload(); };

  const chosen = params.id ? Number(params.id) : null;
  const rows: (Task | Detection)[] = tab === 'noticed' ? noticed.data ?? [] : lists.data?.[tab] ?? [];
  const shown = chosen;
  const item = rows.find((r) => r.id === shown) ?? null;
  const open = (id: number) => (wide ? router.setParams({ id: String(id), tab }) : router.push(`/actions/${id}?tab=${tab}`));
  const setTab = (k: ActionsTab) => router.setParams({ tab: k, id: undefined as unknown as string });
  const back = () => (router.canGoBack() ? router.back() : router.replace(`/actions?tab=${tab}`));

  return (
    <Split
      showDetail={chosen !== null}
      list={<ActionList key={params.q ?? ''} tab={tab} setTab={setTab} lists={lists.data} rows={rows} selected={shown} onOpen={open} initialQ={params.q ?? ''}
        conf={conf} setConf={setConf} error={lists.error || noticed.error} refreshing={lists.loading} onRefresh={reload} />}
      detail={item ? <ActionDetail key={`${tab}-${item.id}`} tab={tab} item={item} onBack={back} onChange={reload} />
        : chosen !== null && (lists.data || noticed.data) ? <Empty text="This action isn’t in this list any more." /> : null}
    />
  );
}

type Item = { kind: 'group'; key: string; title: string; count: number; level?: 1 | 2; area?: string } | { kind: 'row'; r: Task | Detection; indent?: boolean; area?: boolean };
type Lists = { open: Task[]; done: Task[]; dismissed: Task[]; catalog: { type: string; name: string; status: string }[]; due: Due; ideas: Ideas };
const NEW_PRODUCT = 'New product';
type Group = 'project' | 'none';
const NO_PROJECT = 'No project';
const hay = (r: Task | Detection) => [(r as Task).action_summary, (r as Task).title, (r as Task).area, (r as Task).thread_name, (r as Detection).data?.interpreted_intent, (r as Task).action, (r as Task).source_text].filter(Boolean).join(' ').toLowerCase();
const LEAD: Record<ActionsTab, IconName> = { open: 'minus', done: 'check-circle', dismissed: 'x-circle', noticed: 'eye' };

function ActionList({ tab, setTab, lists, rows, selected, onOpen, initialQ, conf, setConf, error, refreshing, onRefresh }: {
  tab: ActionsTab; setTab: (t: ActionsTab) => void; lists: Lists | null;
  rows: (Task | Detection)[]; selected: number | null; onOpen: (id: number) => void; initialQ: string; conf: Conf; setConf: (c: Conf) => void;
  error: string | null; refreshing: boolean; onRefresh: () => void;
}) {
  const t = useTheme();
  const wide = useWide();
  const g = useGutter();
  const ref = useRef<FlatList<Item>>(null);
  const [q, setQ] = useState(initialQ);
  const [area, setArea] = useState('');
  const [group, setGroup] = useState<Group>('project');
  const areas = useMemo(() => {
    const names = new Set<string>();
    lists?.catalog.filter((e) => e.type === 'area' && e.status !== 'rejected').forEach((e) => names.add(e.name));
    lists?.open.forEach((x) => x.area && names.add(x.area));
    return [...names];
  }, [lists]);
  const proposed = lists?.catalog.filter((e) => e.status === 'proposed').length ?? 0;
  const grouped = group === 'project' && tab !== 'noticed';
  const items = useMemo(() => {
    const keep = rows.filter((r) => (!q || hay(r).includes(q.toLowerCase()))
      && (tab === 'noticed' || !area || ((r as Task).area || '') === area));
    if (!grouped) return keep.map((r): Item => ({ kind: 'row', r }));
    const row = (r: Task | Detection, indent = false, area = false): Item => ({ kind: 'row', r, indent, area });
    // Open tab only: what is due sits on top, and ideas split by Soon / Future, new products last.
    const open = tab === 'open';
    const dueOrder = open && lists ? [...lists.due.overdue, ...lists.due.due_today].map((x) => x.id) : [];
    const kindOf = new Map<number, 'soon' | 'future'>();
    if (open && lists) for (const p of lists.ideas.projects) { p.soon.forEach((x) => kindOf.set(x.id, 'soon')); p.future.forEach((x) => kindOf.set(x.id, 'future')); }
    const out: Item[] = [];
    const dueRows = dueOrder.flatMap((id) => keep.filter((r) => r.id === id));
    if (dueRows.length) out.push({ kind: 'group', key: 'g-due', title: 'Due', count: dueRows.length }, ...dueRows.map((r) => row(r, false, true)));
    const taken = new Set(dueRows.map((r) => r.id));
    const by = new Map<string, { plain: (Task | Detection)[]; soon: (Task | Detection)[]; future: (Task | Detection)[] }>();
    const products: (Task | Detection)[] = [];
    for (const r of keep) {
      if (taken.has(r.id)) continue;
      const a = (r as Task).area || NO_PROJECT;
      if (open && a === NEW_PRODUCT) { products.push(r); continue; }
      const g = by.get(a) ?? { plain: [], soon: [], future: [] };
      g[kindOf.get(r.id) ?? 'plain'].push(r);
      by.set(a, g);
    }
    const size = (g: { plain: unknown[]; soon: unknown[]; future: unknown[] }) => g.plain.length + g.soon.length + g.future.length;
    const order = [...by.entries()].sort((a, b) => (a[0] === NO_PROJECT ? 1 : b[0] === NO_PROJECT ? -1 : size(b[1]) - size(a[1])));
    for (const [title, g] of order) {
      out.push({ kind: 'group', key: `g-${title}`, title, count: size(g), area: title === NO_PROJECT ? undefined : title }, ...g.plain.map((r) => row(r)));
      if (g.soon.length) out.push({ kind: 'group', key: `g-${title}-soon`, title: 'Ideas · Soon', count: g.soon.length, level: 2 }, ...g.soon.map((r) => row(r, true)));
      if (g.future.length) out.push({ kind: 'group', key: `g-${title}-future`, title: 'Ideas · Future', count: g.future.length, level: 2 }, ...g.future.map((r) => row(r, true)));
    }
    if (products.length) out.push({ kind: 'group', key: 'g-new-products', title: 'New products', count: products.length }, ...products.map((r) => row(r)));
    return out;
  }, [rows, q, area, tab, grouped, lists]);
  const ids = useMemo(() => items.flatMap((i) => (i.kind === 'row' ? [i.r.id] : [])), [items]);
  const move = (id: number) => {
    onOpen(id);
    const index = items.findIndex((i) => i.kind === 'row' && i.r.id === id);
    if (index >= 0) ref.current?.scrollToIndex({ index, viewPosition: 0.4, animated: true });
  };
  useListKeys(ids, selected, move, wide);
  const first = ids[0] ?? null;
  useEffect(() => { if (wide && selected === null && first !== null) onOpen(first); }, [wide, selected, first, onOpen]);

  return (
    <FlatList
      ref={ref}
      style={{ flex: 1, backgroundColor: t.bg }}
      data={items}
      stickyHeaderIndices={wide ? [0] : undefined}
      keyExtractor={(i) => (i.kind === 'group' ? i.key : String(i.r.id))}
      onScrollToIndexFailed={(f) => ref.current?.scrollToOffset({ offset: f.averageItemLength * f.index, animated: true })}
      refreshing={Platform.OS !== 'web' ? refreshing : undefined}
      onRefresh={Platform.OS !== 'web' ? onRefresh : undefined}
      showsVerticalScrollIndicator={Platform.OS === 'web' && wide}
      ListHeaderComponent={
        <View>
          <ListHeader title="Actions">
            <View style={{ marginHorizontal: -g }}>
              <Tabs value={tab} onChange={setTab} inset={g} items={[
                { key: 'open', label: 'Open', count: lists?.open.length ?? '' },
                { key: 'done', label: 'Done', count: lists?.done.length ?? '' },
                { key: 'dismissed', label: 'Dismissed', count: lists?.dismissed.length ?? '' },
                { key: 'noticed', label: 'Noticed' },
              ]} />
            </View>
            <Field value={q} onChangeText={setQ} placeholder="Search actions" autoCorrect={false} />
            {tab === 'noticed' ? (
              <View style={{ gap: 6 }}>
                <Txt v="label" weight="400" tone="muted">Things the AI noticed but didn’t make into an action. Show those it was at least:</Txt>
                <Segmented a11yLabel="How sure the AI was, at least" value={conf} onChange={setConf} items={CONF.map((c) => ({ key: c, label: CONF_LABEL[c] }))} />
              </View>
            ) : (
              <HStack wrap gap={6}>
                <Select label="Project" value={area} onChange={setArea} items={[{ key: '', label: 'All' }, ...areas.map((a) => ({ key: a, label: a }))]} />
                <Select label="Group" value={group} onChange={setGroup} items={[{ key: 'project', label: 'Project' }, { key: 'none', label: 'None' }]} />
              </HStack>
            )}
            {proposed && tab === 'open' ? (
              <Notice text={`The AI suggested ${proposed} new kind${proposed > 1 ? 's' : ''} or area${proposed > 1 ? 's' : ''} for you to review.`}
                action={<Button size="s" variant="quiet" label="Review" onPress={() => router.navigate('/settings')} />} />
            ) : null}
            <ErrorLine error={error} />
          </ListHeader>
        </View>
      }
      ListEmptyComponent={lists ? <Empty text={q ? 'Nothing matches.' : 'Nothing here.'} /> : error ? undefined : <ListSkeleton />}
      renderItem={({ item }) => item.kind === 'group'
        ? <GroupHeader title={item.title} count={item.count} level={item.level}
          right={item.area ? <Button size="s" variant="quiet" icon="settings" a11yLabel={`${item.area} context`} onPress={() => router.navigate({ pathname: '/settings', params: { area: item.area } } as never)} /> : undefined} />
        : <ActionRowView tab={tab} r={item.r} showArea={!grouped || !!item.area} indent={item.indent} selected={wide && selected === item.r.id} onPress={() => onOpen(item.r.id)} />}
    />
  );
}

function ActionRowView({ tab, r, showArea, indent, selected, onPress }: { tab: ActionsTab; r: Task | Detection; showArea: boolean; indent?: boolean; selected: boolean; onPress: () => void }) {
  const lead = <Icon name={LEAD[tab]} size={15} tone={tab === 'done' ? 'ok' : 'faint'} />;
  if (tab === 'noticed') {
    const d = r as Detection;
    return (
      <ListRow lead={lead} onPress={onPress} selected={selected} dim={d.data.confidence < 0.5} title={d.data.interpreted_intent}>
        <HStack wrap gap={6}><Badge label={kindName(d.data.action)} />{ideaTags(d.data).map((x) => <Badge key={x} label={x} />)}</HStack>
        <Txt v="label" weight="400" tone="faint" num numberOfLines={2}>{[d.thread_name || sourceName(d.source), stamp(d.event_ts), sureness(d.data.confidence)].filter(Boolean).join(' · ')}</Txt>
      </ListRow>
    );
  }
  const x = r as Task;
  const late = !!x.due && tab === 'open' && x.due < isoDay();
  const from = tab === 'done' ? `Done ${stamp(x.resolved_at)} by ${x.resolved_by === 'user' ? 'you' : x.resolved_by}` : [x.thread_name, stamp(x.created_at)].filter(Boolean).join(' · ');
  return (
    <ListRow lead={x.action === 'follow_up' && tab === 'open' ? <Icon name="clock" size={15} tone="acc" /> : lead} indent={indent} onPress={onPress} selected={selected} dim={tab === 'dismissed'} testID={`task-${x.id}`}
      title={(tab === 'done' ? x.outcome || x.action_summary || x.title : x.action_summary || x.title) || 'Untitled action'}>
      <HStack wrap gap={6}>
        <Badge label={kindName(x.action) || '?'} tone={x.action === 'follow_up' ? 'warn' : undefined} icon={x.action === 'follow_up' ? 'clock' : undefined} />
        {x.due ? <Badge label={late ? `Overdue · ${dueLabel(x.due)}` : x.due === isoDay() ? 'Due today' : `Due ${dueLabel(x.due)}`} tone={late ? 'bad' : 'neutral'} icon="calendar" /> : null}
        {x.quotes?.length > 1 ? <Badge label={plural(x.quotes.length, 'quote')} /> : null}
        {showArea && x.area ? <Badge label={x.area} /> : null}
        {ideaTags(x.det_data).map((i) => <Badge key={i} label={i} />)}
        {x.owner && x.owner !== 'me' ? <Badge label={`Owed by ${x.owner}`} tone="warn" /> : null}
        {x.rating ? <Badge label={x.rating === 'want' ? 'You want this' : 'You don’t want this'} tone={x.rating === 'want' ? 'ok' : 'bad'} /> : null}
      </HStack>
      <Txt v="label" weight="400" tone="faint" numberOfLines={2}>{from}</Txt>
    </ListRow>
  );
}
