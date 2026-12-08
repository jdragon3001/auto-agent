import { View } from 'react-native';

import { useAction, useLoad } from '../../data/api';
import { ago, plural, stamp } from '../../data/format';
import type { Rating, Topic } from '../../data/types';
import { Badge, Button, Card, Empty, HStack, Icon, Notice, PageHeader, Row, Screen, Section, Txt, VStack, space, useTheme } from '../../ui';
import { ErrorLine, HubGate } from '../common/HubGate';

export function TopicsScreen() {
  return <HubGate><Inner /></HubGate>;
}

/** Threads of Jack's life that run across conversations, and who he's waiting on. */
function Inner() {
  const { data, error, loading, reload } = useLoad(async (api) => {
    const [open, closed] = await Promise.all([api.topics('open'), api.topics('closed')]);
    return { open, closed };
  }, 'topics', 15000);
  const act = useAction();
  const setState = (tp: Topic, s: 'active' | 'closed') => act.run((a) => a.setTopic(tp.id, s), reload);
  const rateNudge = (tp: Topic, r: Exclude<Rating, null>) => act.run((a) => a.rateNudge(tp.id, tp.nudge_rating === r ? null : r), reload);
  return (
    <Screen refreshing={loading} onRefresh={reload}>
      <PageHeader title="Topics" subtitle="Threads of your life that run across conversations, and who you’re waiting on." />
      <ErrorLine error={error || act.error} />
      <Section title={`Ongoing · ${data?.open.length ?? ''}`}>
        {data && !data.open.length ? <Empty text="Nothing ongoing." /> : null}
        <VStack gap={10}>
          {data?.open.map((tp) => <TopicCard key={tp.id} tp={tp} onClose={() => setState(tp, 'closed')} onRate={(r) => rateNudge(tp, r)} />)}
        </VStack>
      </Section>
      {data?.closed.length ? (
        <Section title={`Closed recently · ${data.closed.length}`}>
          <Card pad={false}>
            {data.closed.map((tp, i) => (
              <Row key={tp.id} last={i === data.closed.length - 1}>
                <HStack>
                  <View style={{ flex: 1 }}>
                    <Txt weight="500">{tp.title}</Txt>
                    <Txt v="small" tone="muted">{tp.outcome || tp.status}</Txt>
                  </View>
                  <Button variant="quiet" icon="rotate-ccw" label="Reopen" onPress={() => setState(tp, 'active')} />
                </HStack>
              </Row>
            ))}
          </Card>
        </Section>
      ) : null}
    </Screen>
  );
}

function TopicCard({ tp, onClose, onRate }: { tp: Topic; onClose: () => void; onRate: (r: 'want' | 'dont_want') => void }) {
  const t = useTheme();
  const meta = [`Updated ${stamp(tp.updated_at)}`, tp.people.join(', '), plural(tp.threads.length, 'conversation')].filter(Boolean).join(' · ');
  return (
    <Card style={{ gap: space.m }}>
      <HStack align="flex-start">
        <View style={{ flex: 1 }}>
          <Txt v="heading">{tp.title}</Txt>
          <Txt v="label" weight="400" tone="faint" style={{ marginTop: 2 }}>{meta}</Txt>
        </View>
        <Badge label={tp.state === 'active' ? 'Active' : tp.state} tone={tp.waiting_on ? 'warn' : 'ok'} />
      </HStack>
      <Txt>{tp.status}</Txt>
      {tp.waiting_on ? (
        <HStack gap={6}><Icon name="clock" size={13} tone="warn" /><Txt v="small" tone="warn">Waiting on {tp.waiting_on}{tp.waiting_since ? ` · ${ago(tp.waiting_since)}` : ''}</Txt></HStack>
      ) : null}
      {tp.nudge_due ? (
        <Notice tone="acc" text={`Suggested follow-up: ${tp.nudge_action}`} action={
          <HStack gap={6}>
            <Button size="s" icon="thumbs-up" a11yLabel="Want this follow-up" variant={tp.nudge_rating === 'want' ? 'good' : 'secondary'} onPress={() => onRate('want')} />
            <Button size="s" icon="thumbs-down" a11yLabel="Don’t want this follow-up" variant={tp.nudge_rating === 'dont_want' ? 'bad' : 'secondary'} onPress={() => onRate('dont_want')} />
          </HStack>} />
      ) : null}
      {tp.actions.length ? (
        <View style={{ borderTopWidth: 1, borderTopColor: t.line, paddingTop: 10, gap: 6 }}>
          {tp.actions.map((a, i) => (
            <HStack key={i} gap={8}>
              <Icon name={a.status === 'open' ? 'square' : 'check-square'} size={14} tone={a.status === 'open' ? 'faint' : 'ok'} />
              <Txt v="small" tone="muted" style={{ flex: 1 }}>{a.action_summary || a.title}</Txt>
            </HStack>
          ))}
        </View>
      ) : null}
      <HStack><Button icon="check" label="Close topic" onPress={onClose} /></HStack>
    </Card>
  );
}
