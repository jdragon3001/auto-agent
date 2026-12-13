import { useState } from 'react';
import { View } from 'react-native';

import { useAction, useLoad } from '../../data/api';
import { addDays, dueLabel, ideaTags, isoDate, isoDay, kindName, plural, stamp } from '../../data/format';
import type { DetData, Detection, Rating, Task, Verdict } from '../../data/types';
import { BackButton, Badge, Button, Card, DetailHeader, Facts, Field, HStack, Screen, Txt, VStack, space, useWide } from '../../ui';
import { sourceName, sureness, toolName, who } from '../../data/words';
import { ErrorLine } from '../common/HubGate';
import { SourceContext } from './SourceContext';
import { syncReminders } from '../notifications/reminders';
import type { ActionsTab } from './ActionsScreen';

const VERDICT_TEXT: Record<Verdict, string> = { correct: 'Heard right', partly: 'Partly right', wrong: 'Noise' };

export function ActionDetail({ tab, item, onBack, onChange }: { tab: ActionsTab; item: Task | Detection; onBack: () => void; onChange: () => void }) {
  const wide = useWide();
  const isTask = tab !== 'noticed';
  const x = item as Task;
  const d = item as Detection;
  const data: DetData = isTask ? x.det_data : d.data;
  const verdict = isTask ? x.verdict : d.verdict;
  const title = isTask ? (tab === 'done' ? x.outcome || x.action_summary || x.title : x.action_summary || x.title) : d.data.interpreted_intent;
  const from = isTask ? [x.from_label || x.thread_name || sourceName(x.source), stamp(x.created_at)].filter(Boolean).join(' · ') : [d.thread_name || sourceName(d.source), stamp(d.event_ts)].filter(Boolean).join(' · ');

  return (
    <Screen maxWidth={4000} pad={false}>
      <DetailHeader back={<BackButton label="Actions" onPress={onBack} />} title={title} meta={from}>
        <HStack wrap gap={6}>
          <Badge label={kindName(isTask ? x.action : d.data.action) || '?'} tone={(isTask ? x.action : d.data.action) === 'follow_up' ? 'warn' : undefined} />
          {isTask && x.due ? <Badge label={`Due ${dueLabel(x.due)}`} tone={tab === 'open' && x.due < isoDay() ? 'bad' : 'neutral'} icon="calendar" /> : null}
          {isTask && x.area ? <Badge label={x.area} /> : null}
          {ideaTags(data).map((t) => <Badge key={t} label={t} />)}
          {data.owner && data.owner !== 'me' ? <Badge label={`Owed by ${data.owner}`} tone="warn" /> : null}
          {verdict ? <Badge label={VERDICT_TEXT[verdict]} tone={verdict === 'correct' ? 'ok' : verdict === 'wrong' ? 'bad' : 'warn'} /> : null}
        </HStack>
      </DetailHeader>
      <View style={{ paddingHorizontal: wide ? 28 : 16, maxWidth: 788, width: '100%' }}>
        {isTask ? <TaskControls key={`${x.id}-${x.rating_note ?? ''}`} tab={tab} x={x} onChange={onChange} /> : <NoticedControls key={`${d.id}-${verdict}-${d.label_note ?? ''}`} d={d} onChange={onChange} />}

        {isTask && tab !== 'done' ? <DueEditor key={`${x.id}-${x.due ?? ''}`} x={x} onChange={onChange} /> : null}

        {isTask && x.quotes?.length > 1 ? (
          <Block title={`What was said · ${plural(x.quotes.length, 'quote')}`}>
            <VStack gap={space.m}>
              {x.quotes.map((q) => (
                <View key={q.detection_id} style={{ gap: 2 }}>
                  <Txt v="bodyL"><Txt v="bodyL" weight="600">{who(q.speaker)}: </Txt>“{q.quote}”</Txt>
                  <Txt v="label" weight="400" tone="faint" numberOfLines={2}>{[q.thread_name, stamp(q.ts), sourceName(q.source)].filter(Boolean).join(' · ')}</Txt>
                </View>
              ))}
            </VStack>
          </Block>
        ) : (
          <Block title="What was said">
            <Txt v="bodyL"><Txt v="bodyL" weight="600">{who(isTask ? x.source_speaker : d.speaker)}: </Txt>“{isTask ? x.source_text : d.data.quote}”</Txt>
          </Block>
        )}

        {isTask && x.thread_id ? <Block title="Where it came from"><SourceContext taskId={x.id} /></Block> : null}

        <Block title="Why the AI flagged it">
          <Card pad={false}>
            <Facts items={[
              { k: 'Intent', v: kindName(data.intent_type) },
              { k: 'How sure', v: sureness(data.confidence) },
              { k: 'Owner', v: who(data.owner) },
              { k: 'Urgency', v: kindName(data.urgency) },
              { k: 'Tools', v: data.tools_needed.map(toolName).join(', ') || 'None' },
            ]} />
            <View style={{ padding: space.l, gap: space.s }}>
              {isTask ? <Txt weight="500">{data.interpreted_intent}</Txt> : null}
              <Txt v="small" tone="muted">Full message: {(isTask ? x.source_text : d.event_text).slice(0, 600)}</Txt>
            </View>
            {isTask ? <HeardRight key={`${isTask ? x.detection_id : d.id}-${verdict}-${(isTask ? x.label_note : d.label_note) ?? ''}`} detId={isTask ? x.detection_id : d.id} verdict={verdict} note={isTask ? x.label_note : d.label_note} onChange={onChange} /> : null}
          </Card>
        </Block>

        <Block title="Context brief"><BriefView detId={isTask ? x.detection_id : d.id} /></Block>

        {(isTask ? x.agent_prompt : data.agent_prompt) ? (
          <Block title="What the agent would be told">
            <Card style={{ padding: space.m }}><Txt v="mono" selectable>{isTask ? x.agent_prompt : data.agent_prompt}</Txt></Card>
          </Block>
        ) : null}
      </View>
    </Screen>
  );
}

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <View style={{ marginTop: space.xxl - 4, gap: space.s }}>
      <Txt v="label" tone="faint" accessibilityRole="header">{title}</Txt>
      {children}
    </View>
  );
}

/** Would Jack want this done, and is it still open. */
function TaskControls({ tab, x, onChange }: { tab: ActionsTab; x: Task; onChange: () => void }) {
  const act = useAction();
  const [why, setWhy] = useState(x.rating_note ?? '');
  const rate = (r: Exclude<Rating, null>) => act.run((a) => a.rate(x.id, x.rating === r ? null : r, why), onChange);
  const status = (s: 'open' | 'done' | 'dismissed') => act.run((a) => a.setTask(x.id, s), onChange);
  return (
    <VStack gap={space.m} style={{ marginTop: space.l }}>
      {tab === 'done' ? (
        <Card style={{ gap: 6 }}>
          <Txt v="label" tone="faint">Done {stamp(x.resolved_at)} by {x.resolved_by === 'user' ? 'you' : x.resolved_by}</Txt>
          <Txt>{x.outcome || x.title}</Txt>
          {x.evidence ? <Txt v="small" tone="muted">“{x.evidence}”</Txt> : null}
        </Card>
      ) : null}
      {tab !== 'done' ? (
        <HStack wrap>
          <Button icon="thumbs-up" label="Want this" variant={x.rating === 'want' ? 'good' : 'secondary'} onPress={() => rate('want')} />
          <Button icon="thumbs-down" label="Don’t want" variant={x.rating === 'dont_want' ? 'bad' : 'secondary'} onPress={() => rate('dont_want')} />
          <Field grow value={why} onChangeText={setWhy} placeholder="Why? (optional)"
            onBlur={() => why !== (x.rating_note ?? '') && act.run((a) => a.rate(x.id, x.rating, why), onChange)} />
        </HStack>
      ) : null}
      <HStack wrap>
        {tab === 'open' ? <Button icon="check" variant="primary" label="Already done" onPress={() => status('done')} /> : null}
        {tab === 'open' ? <Button variant="quiet" icon="x" label="Dismiss" onPress={() => status('dismissed')} /> : null}
        {tab !== 'open' ? <Button icon="rotate-ccw" label="Reopen" onPress={() => status('open')} /> : null}
      </HStack>
      <ErrorLine error={act.error} />
    </VStack>
  );
}

/** A noticed item has no action to rate: say whether it was worth noticing. */
function NoticedControls({ d, onChange }: { d: Detection; onChange: () => void }) {
  const act = useAction();
  const [why, setWhy] = useState(d.label_note ?? '');
  const [cur, setCur] = useState<Verdict | null>(d.verdict);
  const send = (v: Verdict) => { setCur(v); act.run((a) => a.label(d.id, v, why || null), onChange); };
  return (
    <VStack gap={space.m} style={{ marginTop: space.l }}>
      <HStack wrap>
        <Button icon="thumbs-up" variant={cur === 'correct' ? 'good' : 'primary'} label="Good catch" onPress={() => send('correct')} />
        <Button icon="thumbs-down" variant={cur === 'wrong' ? 'bad' : 'quiet'} label="Not useful" onPress={() => send('wrong')} />
        <Field grow value={why} onChangeText={setWhy} placeholder="Why? (optional)"
          onBlur={() => cur && why !== (d.label_note ?? '') && act.run((a) => a.label(d.id, cur, why || null), onChange)} />
      </HStack>
      <ErrorLine error={act.error} />
    </VStack>
  );
}

/** "Did the AI hear you right?": the verdict on one detection, with an optional note on why. */
function HeardRight({ detId, verdict, note, onChange }: { detId: number; verdict: Verdict | null; note: string | null; onChange: () => void }) {
  const act = useAction();
  const [why, setWhy] = useState(note ?? '');
  const [cur, setCur] = useState<Verdict | null>(verdict);
  const send = (v: Verdict) => { setCur(v); act.run((a) => a.label(detId, v, why || null), onChange); };
  return (
    <View style={{ padding: space.l, paddingTop: 0, gap: space.s }}>
      <HStack wrap>
        <Txt v="small" weight="600" style={{ marginRight: 4 }}>Did it hear you right?</Txt>
        <Button size="s" label="Heard right" variant={cur === 'correct' ? 'good' : 'secondary'} onPress={() => send('correct')} />
        <Button size="s" label="Partly" variant={cur === 'partly' ? 'selected' : 'secondary'} onPress={() => send('partly')} />
        <Button size="s" label="Noise" variant={cur === 'wrong' ? 'bad' : 'secondary'} onPress={() => send('wrong')} />
        <Field grow value={why} onChangeText={setWhy} placeholder="Note (optional)"
          onBlur={() => cur && why !== (note ?? '') && act.run((a) => a.label(detId, cur, why || null), onChange)} />
      </HStack>
      <ErrorLine error={act.error} />
    </View>
  );
}

/** The context brief made for a confident new detection, if there is one. */
function BriefView({ detId }: { detId: number }) {
  const [more, setMore] = useState(false);
  const { data: b, error } = useLoad((api) => api.brief(detId), `brief-${detId}`);
  if (error) return <Txt v="small" tone="faint">No brief (yet). Briefs are made for confident new detections.</Txt>;
  if (!b) return <Txt v="small" tone="faint">Loading…</Txt>;
  if (!b.data) return <Txt v="small" tone="faint">Brief failed: {b.meta?.error || 'unknown'}</Txt>;
  const d = b.data, m = b.meta || {};
  return (
    <Card style={{ gap: space.s }}>
      <HStack wrap gap={6}>
        <Badge label={kindName(d.verdict)} tone="ok" />
        {d.project && d.project !== 'unknown' ? <Badge label={`${d.project} · ${sureness(Number(d.project_confidence)).toLowerCase()}`} /> : null}
      </HStack>
      <Txt weight="500">{d.resolved_intent}</Txt>
      <Txt v="small" tone="muted">{d.summary}</Txt>
      {d.key_facts.length ? (
        <VStack gap={4}>
          {d.key_facts.map((f, i) => <Txt key={i} v="small">• {f.fact} <Txt v="small" tone="faint">({f.source})</Txt></Txt>)}
        </VStack>
      ) : null}
      {d.open_questions.length ? <Txt v="small" tone="muted">Open: {d.open_questions.join(' · ')}</Txt> : null}
      <Card style={{ padding: space.m }}><Txt v="mono" selectable>{d.refined_agent_prompt}</Txt></Card>
      <Txt v="label" weight="400" tone="faint">Sources: {d.sources_consulted.join(', ')}</Txt>
      <Button size="s" variant="quiet" icon={more ? 'chevron-up' : 'chevron-down'} label="Details" onPress={() => setMore(!more)} style={{ alignSelf: 'flex-start', marginLeft: -8 }} />
      {more ? <Txt v="label" weight="400" tone="faint" num>{`${m.model ?? 'Model unknown'} · $${(m.cost_usd ?? 0).toFixed(3)} · ${Math.round((m.latency_ms ?? 0) / 1000)} s`}</Txt> : null}
    </Card>
  );
}

/** When to follow up. A date, empty for none; changing it moves the iPhone reminder too. */
function DueEditor({ x, onChange }: { x: Task; onChange: () => void }) {
  const act = useAction();
  const [v, setV] = useState(x.due ?? '');
  const ok = v === '' || isoDate(v);
  const save = (due: string | null) => act.run((a) => a.setDue(x.id, due), () => { onChange(); syncReminders(); });
  return (
    <Block title="Due">
      <HStack wrap>
        <Field value={v} onChangeText={setV} placeholder="YYYY-MM-DD" accessibilityLabel="Due date" autoCorrect={false} autoCapitalize="none" style={{ width: 150 }}
          onSubmitEditing={() => ok && v !== (x.due ?? '') && save(v || null)} />
        <Button label="Save" variant="primary" disabled={!ok || v === (x.due ?? '')} onPress={() => save(v || null)} />
        <Button size="s" label="Today" onPress={() => save(isoDay())} />
        <Button size="s" label="Tomorrow" onPress={() => save(addDays(1))} />
        <Button size="s" label="Next week" onPress={() => save(addDays(7))} />
        {x.due ? <Button size="s" variant="quiet" label="Clear" onPress={() => save(null)} /> : null}
      </HStack>
      {!ok ? <Txt v="small" tone="bad">Use the form 2026-12-17.</Txt> : null}
      <ErrorLine error={act.error} />
    </Block>
  );
}
