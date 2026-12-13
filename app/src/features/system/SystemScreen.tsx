import { useWindowDimensions, View } from 'react-native';

import { useLoad } from '../../data/api';
import { clock, kindName, secondsAgo } from '../../data/format';
import { deviceName, deviceState, partName, sourceName, summarize, toolName, who } from '../../data/words';
import { Bars, Card, Dot, HStack, PageHeader, Row, Screen, Section, Skeleton, Txt, VStack, space, useWide } from '../../ui';
import { ErrorLine, HubGate } from '../common/HubGate';

export function SystemScreen() {
  return <HubGate><Inner /></HubGate>;
}

/** What is being captured, and whether every part of the hub is running. */
function Inner() {
  const wide = useWide();
  const width = useWindowDimensions().width;
  const stats = useLoad((api) => api.stats(), 'stats', 15000);
  const feed = useLoad((api) => api.events(200), 'feed', 15000);
  const s = stats.data;
  const health = s ? summarize(s) : null;
  const down = s ? Object.entries(s.health || {}).filter(([, h]) => !h.ok) : [];
  const tiles = s ? [
    { v: s.events, k: 'Events captured' }, { v: s.tasks?.open ?? 0, k: 'Open actions' }, { v: s.tasks?.done ?? 0, k: 'Done' },
    { v: s.pending, k: 'Waiting to classify' }, { v: s.detections, k: 'Detections' }, { v: s.run_errors, k: 'Classifier errors', bad: s.run_errors > 0 },
  ] : [];
  const col = width < 600 ? '46%' : '31%';
  return (
    <Screen maxWidth={820} refreshing={stats.loading} onRefresh={() => { stats.reload(); feed.reload(); }}>
      <PageHeader title="System" subtitle="What’s being captured, and whether every part is running." />
      <ErrorLine error={stats.error} />
      {health ? (
        <Card style={{ marginBottom: space.xl, gap: space.s }}>
          <HStack gap={10}>
            <Dot on tone={health.tone} />
            <Txt v="heading" tone={health.tone === 'ok' ? 'text' : health.tone}>{health.tone === 'ok' ? 'Capture is running' : health.title}</Txt>
          </HStack>
          {health.tone === 'ok' ? (
            <Txt v="small" tone="muted">{Object.keys(s?.health || {}).map(partName).join(', ')} all responding.</Txt>
          ) : (
            <VStack gap={4}>
              {down.map(([name, h]) => <Txt key={name} v="small" tone="bad">{partName(name)} is down{h.error ? `: ${h.error}` : ''}{h.hint ? ` (${h.hint})` : ''}</Txt>)}
              {health.lines.filter((l) => !l.endsWith('is down')).map((l) => <Txt key={l} v="small" tone="muted">{l}</Txt>)}
            </VStack>
          )}
        </Card>
      ) : stats.error ? null : <Card style={{ marginBottom: space.xl, gap: space.s }}><Skeleton width="40%" height={16} /><Skeleton width="65%" /></Card>}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginBottom: space.xxl }}>
        {s ? tiles.map((x) => (
          <Card key={x.k} style={{ flexGrow: 1, flexBasis: col, gap: 2 }}>
            <Txt v="title" num tone={x.bad ? 'bad' : 'text'}>{x.v.toLocaleString()}</Txt>
            <Txt v="label" weight="400" tone={x.bad ? 'bad' : 'faint'}>{x.k}</Txt>
          </Card>
        )) : stats.error ? null : Array.from({ length: 6 }, (_, i) => (
          <Card key={i} style={{ flexGrow: 1, flexBasis: col, gap: 8 }}><Skeleton width="45%" height={20} /><Skeleton width="70%" /></Card>
        ))}
      </View>
      {s ? (
        <Section title="Devices">
          <Card pad={false}>
            {Object.entries(s.devices || {}).map(([name, d], i, all) => (
              <Row key={name} last={i === all.length - 1}>
                <HStack>
                  <Dot on={d.state === 'listening' && d.seconds_ago < 300} />
                  <Txt weight="500" style={{ flex: 1 }}>{deviceName(name)}</Txt>
                  <Txt v="small" tone="muted" num style={{ flexShrink: 1, textAlign: 'right' }}>{deviceState(d)}{d.app_state && d.app_state !== 'active' ? `, app in ${d.app_state}` : ''} · {secondsAgo(d.seconds_ago)}</Txt>
                </HStack>
              </Row>
            ))}
            {!Object.keys(s.devices || {}).length ? <Row last><Txt v="small" tone="faint">No phone has checked in.</Txt></Row> : null}
          </Card>
        </Section>
      ) : null}
      {s ? (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 10, marginBottom: space.xxl }}>
          {([['What it would do', s.detections_by_action, kindName], ['Tools it would need', s.tools_needed, toolName], ['Where events came from', s.events_by_source, sourceName]] as const).map(([title, data, label]) => (
            <Card key={title} style={{ flexGrow: 1, flexBasis: 260, gap: space.m }}>
              <Txt v="label" tone="faint">{title}</Txt>
              <Bars data={data} label={label} />
            </Card>
          ))}
        </View>
      ) : null}
      {!s && !stats.error ? (
        <View style={{ gap: 10, marginBottom: space.xxl }}>
          <Card style={{ gap: 8 }}><Skeleton width="30%" height={16} /><Skeleton width="70%" /></Card>
          <Card style={{ gap: 8, height: 190 }}><Skeleton width="25%" /><Skeleton width="90%" /><Skeleton width="70%" /><Skeleton width="80%" /></Card>
        </View>
      ) : null}
      <Section title="Raw feed" hint="Everything captured, newest first.">
        <ErrorLine error={feed.error} />
        <Card pad={false}>
          {(feed.data ?? []).map((e, i, all) => (
            <Row key={e.id} last={i === all.length - 1} style={{ flexDirection: wide ? 'row' : 'column', gap: wide ? space.m : 2 }}>
              <Txt v="label" weight="400" tone="faint" num style={wide ? { width: 70 } : undefined}>{clock(e.ts)}</Txt>
              <Txt v="label" weight="400" tone="muted" style={wide ? { width: 160 } : undefined} numberOfLines={1}>{sourceName(e.source)} · {who(e.speaker)}</Txt>
              <Txt v="small" style={{ flex: wide ? 1 : undefined }} selectable>{e.thread_name ? `[${e.thread_name}] ` : ''}{e.text}</Txt>
            </Row>
          ))}
          {!feed.data && !feed.error ? <View style={{ padding: space.l, gap: space.m }}>{[0, 1, 2, 3].map((i) => <Skeleton key={i} width={i % 2 ? '80%' : '60%'} />)}</View> : null}
        </Card>
      </Section>
    </Screen>
  );
}
