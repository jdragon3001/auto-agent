import { View } from 'react-native';

import { useLoad } from '../../data/api';
import { clock, secondsAgo } from '../../data/format';
import { Bars, Card, Dot, HStack, Notice, PageHeader, Row, Screen, Section, Txt, VStack, space, useWide } from '../../ui';
import { ErrorLine, HubGate } from '../common/HubGate';

export function SystemScreen() {
  return <HubGate><Inner /></HubGate>;
}

/** What is being captured, and whether every part of the hub is running. */
function Inner() {
  const wide = useWide();
  const stats = useLoad((api) => api.stats(), 'stats', 15000);
  const feed = useLoad((api) => api.events(200), 'feed', 15000);
  const s = stats.data;
  const down = s ? Object.entries(s.health || {}).filter(([, h]) => !h.ok) : [];
  const tiles = s ? [
    [s.events, 'Events captured'], [s.detections, 'Detections'], [s.pending, 'Waiting to classify'], [s.run_errors, 'Classifier errors'],
    [s.tasks?.open ?? 0, 'Open actions'], [s.tasks?.done ?? 0, 'Done'],
  ] as const : [];
  return (
    <Screen maxWidth={980} refreshing={stats.loading} onRefresh={() => { stats.reload(); feed.reload(); }}>
      <PageHeader title="System" subtitle="What’s being captured, and whether every part is running." />
      <ErrorLine error={stats.error} />
      {s ? (
        <VStack gap={space.s} style={{ marginBottom: space.xl }}>
          {down.length ? down.map(([name, h]) => <Notice key={name} tone="bad" text={`${name} down: ${h.error ?? ''}${h.hint ? ` (${h.hint})` : ''}`} />)
            : <Notice tone="ok" text={`${Object.keys(s.health || {}).join(', ')}: all running.`} />}
        </VStack>
      ) : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginBottom: space.xxl }}>
        {tiles.map(([v, k]) => (
          <Card key={k} style={{ flexGrow: 1, flexBasis: wide ? 140 : 140, gap: 2 }}>
            <Txt v="title" num>{v.toLocaleString()}</Txt>
            <Txt v="label" weight="400" tone="faint">{k}</Txt>
          </Card>
        ))}
      </View>
      {s ? (
        <Section title="Devices">
          <Card pad={false}>
            {Object.entries(s.devices || {}).map(([name, d], i, all) => (
              <Row key={name} last={i === all.length - 1}>
                <HStack>
                  <Dot on={d.state === 'listening' && d.seconds_ago < 300} />
                  <Txt weight="500" style={{ flex: 1, textTransform: 'capitalize' }}>{name}</Txt>
                  <Txt v="small" tone="muted" num>{[d.state, d.app_state].filter(Boolean).join(' · ')} · {secondsAgo(d.seconds_ago)}</Txt>
                </HStack>
              </Row>
            ))}
            {!Object.keys(s.devices || {}).length ? <Row last><Txt v="small" tone="faint">No phone has checked in.</Txt></Row> : null}
          </Card>
        </Section>
      ) : null}
      {s ? (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginBottom: space.xxl }}>
          {([['Would-do actions', s.detections_by_action], ['Tools needed', s.tools_needed], ['Events by source', s.events_by_source]] as const).map(([title, data]) => (
            <Card key={title} style={{ flexGrow: 1, flexBasis: 260, gap: space.m }}>
              <Txt v="label" tone="faint">{title}</Txt>
              <Bars data={data} />
            </Card>
          ))}
        </View>
      ) : null}
      <Section title="Raw feed" hint="Everything captured, newest first.">
        <ErrorLine error={feed.error} />
        <Card pad={false}>
          {(feed.data ?? []).map((e, i, all) => (
            <Row key={e.id} last={i === all.length - 1} style={{ flexDirection: wide ? 'row' : 'column', gap: wide ? space.m : 2 }}>
              <Txt v="label" weight="400" tone="faint" num style={wide ? { width: 70 } : undefined}>{clock(e.ts)}</Txt>
              <Txt v="label" weight="400" tone="muted" style={wide ? { width: 160 } : undefined} numberOfLines={1}>{e.source} · {e.speaker}</Txt>
              <Txt v="small" style={{ flex: wide ? 1 : undefined }} selectable>{e.thread_name ? `[${e.thread_name}] ` : ''}{e.text}</Txt>
            </Row>
          ))}
        </Card>
      </Section>
    </Screen>
  );
}
