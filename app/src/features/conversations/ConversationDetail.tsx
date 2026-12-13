import { router } from 'expo-router';
import { ComponentRef, useRef, useState } from 'react';
import { Platform, ScrollView, View } from 'react-native';

import { useAction, useLoad } from '../../data/api';
import { clock, kindName, minutes, stamp } from '../../data/format';
import type { Conversation, Notes } from '../../data/types';
import {
  BackButton, Badge, Button, Card, DetailHeader, Empty, Field, HStack, Markdown, Row, Screen, Tabs, Txt, VStack, space, useWide,
} from '../../ui';
import { ErrorLine } from '../common/HubGate';
import { SpeakersPanel } from './SpeakersPanel';
import { isDictation, mediumOf, stateTone, statusLine, titleOf, withWhom } from './status';
import { Transcript } from './Transcript';
import { useLiveLines } from './useLiveLines';

const NONE: never[] = [];
type Tab = 'notes' | 'transcript' | 'speakers' | 'actions' | 'history';

export function ConversationDetail({ id, onBack, onOpen }: { id: number; onBack: () => void; onOpen: (id: number) => void }) {
  const { data: c, error, reload, loading } = useLoad((api) => api.conversation(id), `conv-${id}`, 15000);
  const [picked, setTab] = useState<Tab | null>(null);
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const atEnd = useRef(true);
  const { lines, live } = useLiveLines(id, c?.transcript ?? NONE, c?.state ?? 'noted', reload);
  const act = useAction();
  const wide = useWide();

  if (!c) return <Screen><BackButton label="Conversations" onPress={onBack} /><ErrorLine error={error} />{error ? null : <Empty text="Loading…" />}</Screen>;

  const [cur, ...older] = c.versions;
  const tab: Tab = picked ?? (live && !cur ? 'transcript' : 'notes');
  const m = mediumOf(c);
  const who = withWhom(c, cur?.people);
  const canRewrite = ['noted', 'failed', 'short'].includes(c.state);
  const tabs = [
    { key: 'notes' as Tab, label: 'Notes' },
    { key: 'transcript' as Tab, label: 'Transcript', count: lines.length },
    ...(m.spoken ? [{ key: 'speakers' as Tab, label: 'Speakers', count: c.speakers.length }] : []),
    { key: 'actions' as Tab, label: 'Actions', count: c.actions.length },
    ...(older.length ? [{ key: 'history' as Tab, label: 'Earlier notes', count: older.length }] : []),
  ];
  const when = new Date(c.start_ts * 1000).toLocaleString([], { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });

  return (
    <Screen pad={false} maxWidth={4000} refreshing={loading} onRefresh={reload} scrollRef={scroll} scrollProps={{
      scrollEventThrottle: 100,
      onScroll: (e) => { const n = e.nativeEvent; atEnd.current = n.layoutMeasurement.height + n.contentOffset.y >= n.contentSize.height - 80; },
      onContentSizeChange: () => { if (live && tab === 'transcript' && atEnd.current) scroll.current?.scrollToEnd({ animated: false }); },
    }}>
      <DetailHeader
        back={<BackButton label="Conversations" onPress={onBack} />}
        title={cur?.title || (live && !c.title ? 'Listening…' : titleOf(c))}
        meta={`${when} – ${clock(c.end_ts)} · ${minutes(c.start_ts, c.end_ts)} min · ${c.words.toLocaleString()} words`}
        right={canRewrite ? <Button icon="refresh-cw" label={cur ? 'Rewrite notes' : 'Write notes anyway'} onPress={() => act.run((a) => a.rewrite(id), reload)} /> : null}>
        <HStack wrap gap={6} align="center">
          <Badge label={m.name} icon={m.icon} tone="acc" />
          {who ? <Txt v="small" weight="500" tone="muted">{who}</Txt> : null}
          {live ? <Badge label={c.state === 'open' ? 'Live' : 'Ending'} tone="ok" /> : null}
          {live || (c.state === 'short' && isDictation(c)) ? null : <Badge label={statusLine({ ...c, hasNotes: !!cur, closes_at: null })} tone={stateTone(c)} />}
          {cur && cur.kind !== 'conversation' ? <Badge label={cur.kind} /> : null}
        </HStack>
        {c.continues ? <LinkLine text={`Continues “${c.continues.title}” from ${clock(c.continues.start_ts)}`} onPress={() => onOpen(c.continues!.id)} /> : null}
        {c.continued_by.map((l) => <LinkLine key={l.id} text={`Picked back up at ${clock(l.start_ts)}: “${l.title}”`} onPress={() => onOpen(l.id)} />)}
      </DetailHeader>
      <Tabs items={tabs} value={tab} onChange={setTab} inset={wide ? 28 : 16} />
      <Body>
        <ErrorLine error={act.error || error} />
        {tab === 'notes' ? (cur ? <NotesView key={`${cur.id}-${cur.grade?.note ?? ''}`} n={cur} onChange={reload} /> : <Empty text={c.state === 'short' && isDictation(c) ? 'Dictated to an AI app, so no notes were written.' : statusLine({ ...c, hasNotes: false })} />) : null}
        {tab === 'transcript' ? <Transcript lines={lines} live={live} /> : null}
        {tab === 'speakers' ? <SpeakersPanel c={c} onChange={reload} /> : null}
        {tab === 'actions' ? <ConversationActions c={c} /> : null}
        {tab === 'history' ? <VStack gap={space.xl}>{older.map((n) => <Card key={`${n.id}-${n.grade?.note ?? ''}`}><NotesView n={n} onChange={reload} compact /></Card>)}</VStack> : null}
      </Body>
    </Screen>
  );
}

export function Body({ children }: { children: React.ReactNode }) {
  const wide = useWide();
  return <View style={{ paddingHorizontal: wide ? 28 : 16, paddingTop: space.xl, maxWidth: 680, width: '100%' }}>{children}</View>;
}

function LinkLine({ text, onPress }: { text: string; onPress: () => void }) {
  return <Button variant="quiet" size="s" icon="corner-up-left" label={text} onPress={onPress} style={{ alignSelf: 'flex-start', marginLeft: -8 }} />;
}

/** One version of a conversation's notes, with Jack's grade of them. */
export function NotesView({ n, onChange, compact }: { n: Notes; onChange: () => void; compact?: boolean }) {
  const act = useAction();
  const [why, setWhy] = useState(n.grade?.note ?? '');
  const verdict = n.grade?.verdict ?? null;
  const grade = (v: 'good' | 'bad') => act.run((a) => a.grade(n.id, verdict === v && !why ? null : v, why), onChange);
  return (
    <View>
      {compact ? <Txt v="heading" style={{ marginBottom: 6 }}>{n.title}</Txt> : null}
      <Txt v="bodyL" style={{ marginBottom: space.xl }}>{n.summary}</Txt>
      {n.highlights.length ? (
        <Card style={{ marginBottom: space.xl, gap: space.s }}>
          <Txt v="label" tone="acc">You flagged</Txt>
          {n.highlights.map((h, i) => (
            <View key={i}>
              <Txt>“{h.quote}”</Txt>
              <Txt v="small" tone="muted">{h.why}</Txt>
            </View>
          ))}
        </Card>
      ) : null}
      <Markdown text={n.notes} />
      <Txt v="label" weight="400" tone="faint" style={{ marginBottom: space.l }}>
        Written {stamp(n.created_at)} · {n.model.replace('claude-', '').replaceAll('-', ' ')} · {n.prompt_id ? `prompt v${n.prompt_id}` : 'default prompt'}
        {n.people.length ? ` · ${n.people.join(', ')}` : ''}
      </Txt>
      <Card style={{ gap: space.m }}>
        <Txt v="small" weight="600">Were these notes right?</Txt>
        <HStack wrap>
          <Button icon="thumbs-up" label="Good notes" variant={verdict === 'good' ? 'good' : 'secondary'} onPress={() => grade('good')} />
          <Button icon="thumbs-down" label="Not right" variant={verdict === 'bad' ? 'bad' : 'secondary'} onPress={() => grade('bad')} />
          <Field grow value={why} onChangeText={setWhy} placeholder="Why? What was good, missing or wrong. This tunes the prompt."
            onBlur={() => verdict && why !== (n.grade?.note ?? '') && act.run((a) => a.grade(n.id, verdict, why), onChange)} />
        </HStack>
        <ErrorLine error={act.error} />
      </Card>
    </View>
  );
}

function ConversationActions({ c }: { c: Conversation }) {
  return (
    <View>
      <Txt v="label" tone="faint" style={{ marginBottom: space.s }}>Actions logged from this conversation</Txt>
      {c.actions.length ? (
        <Card pad={false} style={{ marginBottom: space.xxl }}>
          {c.actions.map((a, i) => (
            <Row key={a.id} last={i === c.actions.length - 1} onPress={() => router.navigate(`/actions/${a.id}?tab=${a.status}` as never)}>
              <HStack gap={10}>
                <Badge label={kindName(a.action)} tone="acc" />
                <Txt v="small" style={{ flex: 1 }}>{a.action_summary || a.title}</Txt>
                <Badge label={a.status === 'open' ? 'Open' : a.status === 'done' ? 'Done' : 'Dismissed'} tone={a.status === 'done' ? 'ok' : 'neutral'} />
              </HStack>
            </Row>
          ))}
        </Card>
      ) : <Empty text="No actions were logged from this conversation." />}
      {c.topics.length ? (
        <>
          <Txt v="label" tone="faint" style={{ marginBottom: space.s }}>Topics</Txt>
          <VStack>
            {c.topics.map((tp) => (
              <Card key={tp.id} style={{ gap: 2 }}>
                <Txt weight="600">{tp.title}</Txt>
                <Txt v="small" tone="muted">{tp.status}</Txt>
              </Card>
            ))}
          </VStack>
        </>
      ) : null}
    </View>
  );
}

export const isWeb = Platform.OS === 'web';
