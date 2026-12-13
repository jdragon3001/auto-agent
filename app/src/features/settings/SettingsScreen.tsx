import { useState } from 'react';
import { View } from 'react-native';

import { useAction, useLoad } from '../../data/api';
import { kindName, stamp } from '../../data/format';
import type { CatalogEntry } from '../../data/types';
import { Avatar, Badge, Button, Card, Empty, Field, HStack, PageHeader, Row, Screen, Section, Segmented, Txt, VStack, space, useTheme } from '../../ui';
import { ErrorLine, HubGate } from '../common/HubGate';
import { ContextSections, ReminderSwitch } from './ContextSections';

export function SettingsScreen() {
  return <HubGate><Inner /></HubGate>;
}

function Inner() {
  const t = useTheme();
  const { data, error, reload, loading } = useLoad(async (api) => {
    const [catalog, prompt, settings, voices] = await Promise.all([api.catalog(), api.prompt(), api.settings(), api.voices()]);
    return { catalog, prompt, settings, voices };
  }, 'settings');
  const act = useAction();
  return (
    <Screen refreshing={loading} onRefresh={reload}>
      <PageHeader title="Settings" />
      <ErrorLine error={error || act.error} />
      <Section title="Appearance">
        <Segmented a11yLabel="Appearance" value={t.appearance} onChange={t.setAppearance}
          items={[{ key: 'system', label: 'Match system' }, { key: 'light', label: 'Light' }, { key: 'dark', label: 'Dark' }]} />
      </Section>
      <ReminderSwitch />
      <ContextSections />
      {data ? (
        <>
          <Catalog entries={data.catalog} onChange={reload} />
          <NotesPrompt key={data.prompt.body} prompt={data.prompt} onChange={reload} />
          <ConversationSettings key={JSON.stringify(data.settings)} values={data.settings} />
          <Section title="Known voices" hint="Your own voice is learned from your dictation; name others from a conversation.">
            <Card pad={false}>
              {data.voices.map((v, i) => (
                <Row key={v.id} last={i === data.voices.length - 1}>
                  <HStack gap={space.m}>
                    <Avatar text={v.name} tone={v.is_me ? 'acc' : 'ok'} />
                    <View style={{ flex: 1 }}>
                      <Txt weight="500">{v.name}{v.is_me ? <Txt tone="faint"> (you)</Txt> : null}</Txt>
                      <Txt v="label" weight="400" tone="faint" num>{v.prints} sample{v.prints === 1 ? '' : 's'} · {Math.round(v.seconds)} s</Txt>
                    </View>
                    <Button variant="quiet" label="Forget" onPress={() => act.run((a) => a.forgetVoice(v.id), reload)} />
                  </HStack>
                </Row>
              ))}
              {!data.voices.length ? <Empty text="None yet." /> : null}
            </Card>
          </Section>
        </>
      ) : error ? null : <Empty text="Loading…" />}
    </Screen>
  );
}

/** The kinds of action and areas the AI picks from. New ones it suggests wait here for a yes or no. */
function Catalog({ entries, onChange }: { entries: CatalogEntry[]; onChange: () => void }) {
  const act = useAction();
  const [area, setArea] = useState('');
  const [desc, setDesc] = useState('');
  const decide = (e: CatalogEntry, status: 'approved' | 'rejected') => act.run((a) => a.decide({ type: e.type, name: e.name, status }), onChange);
  const group = (type: 'action' | 'area', title: string) => {
    const rows = entries.filter((e) => e.type === type);
    const sorted = [...rows.filter((e) => e.status === 'proposed'), ...rows.filter((e) => e.status !== 'proposed')];
    const fresh = rows.filter((e) => e.status === 'proposed').length;
    return (
      <View style={{ gap: space.s }}>
        <Txt v="small" weight="600">{title}{fresh ? <Txt v="small" tone="warn"> · {fresh} new for you to review</Txt> : null}</Txt>
        <Card pad={false}>
          {sorted.map((e, i) => (
            <Row key={e.name} last={i === sorted.length - 1} dim={e.status === 'rejected'}>
              <HStack wrap align="flex-start" gap={space.m}>
                <View style={{ flexGrow: 1, flexBasis: 220, gap: 2 }}>
                  <HStack gap={6}>
                    <Txt weight="500">{type === 'action' ? kindName(e.name) : e.name}</Txt>
                    {e.status === 'proposed' ? <Badge label="New" tone="warn" /> : e.status === 'rejected' ? <Badge label="Not used" /> : null}
                  </HStack>
                  {e.description ? <Txt v="small" tone="muted">{e.description}</Txt> : null}
                  <Txt v="label" weight="400" tone="faint" num>Used {e.n} · {e.want} want · {e.dont_want} don’t want</Txt>
                </View>
                <HStack gap={6}>
                  {e.status !== 'approved' ? <Button size="s" icon="check" label="Keep" onPress={() => decide(e, 'approved')} /> : null}
                  {e.status !== 'rejected' ? <Button size="s" variant="quiet" label="Don’t use" onPress={() => decide(e, 'rejected')} /> : null}
                </HStack>
              </HStack>
            </Row>
          ))}
        </Card>
      </View>
    );
  };
  return (
    <Section title="Kinds of actions and areas" hint="The AI picks from these and may suggest new ones. Keep the ones you want it to use.">
      <VStack gap={space.xl}>
        {group('action', 'Kinds of actions')}
        {group('area', 'Areas')}
        <HStack wrap>
          <Field value={area} onChangeText={setArea} placeholder="New area, e.g. Gravity" style={{ width: 200 }} />
          <Field grow value={desc} onChangeText={setDesc} placeholder="What it is, in a line" />
          <Button icon="plus" label="Add area" disabled={!area.trim()}
            onPress={() => act.run((a) => a.decide({ type: 'area', name: area.trim(), status: 'approved', description: desc }), () => { setArea(''); setDesc(''); onChange(); })} />
        </HStack>
        <ErrorLine error={act.error} />
      </VStack>
    </Section>
  );
}

/** How notes are written. Saving makes a new version, so grades show which prompt works. */
function NotesPrompt({ prompt, onChange }: { prompt: { body: string; default: string; versions: { id: number; body: string; note: string; created_at: number }[] }; onChange: () => void }) {
  const act = useAction();
  const [body, setBody] = useState(prompt.body);
  const [note, setNote] = useState('');
  const [saved, setSaved] = useState('');
  return (
    <Section title="Notes prompt" hint="How notes are written. Saving makes a new version; notes remember which version wrote them, so grades show which prompt works. Existing notes change only when you rewrite them.">
      <Field code multiline value={body} onChangeText={setBody} style={{ minHeight: 240 }} accessibilityLabel="Notes prompt" />
      <HStack wrap>
        <Field grow value={note} onChangeText={setNote} placeholder="What you changed and why (optional)" />
        <Button variant="primary" label="Save as new version" disabled={body.trim().length < 20 || body === prompt.body}
          onPress={() => act.run((a) => a.savePrompt(body, note), () => { setNote(''); setSaved('Saved as a new version.'); onChange(); })} />
        <Button variant="quiet" label="Load the built-in default" onPress={() => setBody(prompt.default)} />
      </HStack>
      {saved ? <Txt v="small" tone="ok">{saved}</Txt> : null}
      <ErrorLine error={act.error} />
      {prompt.versions.length ? (
        <Card pad={false}>
          {prompt.versions.map((v, i) => (
            <Row key={v.id} last={i === prompt.versions.length - 1}>
              <HStack>
                <Badge label={`v${v.id}`} />
                <Txt v="small" tone="muted" style={{ flex: 1 }} numberOfLines={1}>{stamp(v.created_at)}{v.note ? ` · ${v.note}` : ''}</Txt>
                <Button size="s" variant="quiet" label="Load" onPress={() => setBody(v.body)} />
              </HStack>
            </Row>
          ))}
        </Card>
      ) : null}
    </Section>
  );
}

const MODELS = [{ key: 'claude-sonnet-5-5', label: 'Sonnet' }, { key: 'claude-haiku-5-5', label: 'Haiku' }, { key: 'claude-opus-5-5', label: 'Opus' }];
const DELIVERY = [{ key: 'dashboard_push', label: 'Dashboard + phone' }, { key: 'imessage_self', label: 'iMessage to myself' }];

function ConversationSettings({ values }: { values: Record<string, string> }) {
  const act = useAction();
  const [v, setV] = useState(values);
  const [msg, setMsg] = useState('');
  const save = (key: string, value: string) => {
    setV((o) => ({ ...o, [key]: value }));
    act.run((a) => a.saveSetting(key, value).then((s) => { setV(s); setMsg('Saved.'); }));
  };
  const num = (key: string, label: string, help: string, last = false) => (
    <Row last={last}>
      <HStack wrap gap={space.m}>
        <View style={{ flexGrow: 1, flexBasis: 240 }}><Txt>{label}</Txt><Txt v="label" weight="400" tone="faint">{help}</Txt></View>
        <Field value={v[key] ?? ''} keyboardType="decimal-pad" accessibilityLabel={label} style={{ width: 110 }}
          onChangeText={(x) => setV((o) => ({ ...o, [key]: x }))} onBlur={() => v[key] !== values[key] && save(key, v[key])} onSubmitEditing={() => save(key, v[key])} />
      </HStack>
    </Row>
  );
  const choice = (key: string, label: string, items: { key: string; label: string }[]) => (
    <Row>
      <View style={{ gap: space.s }}>
        <Txt>{label}</Txt>
        <Segmented a11yLabel={label} value={v[key] ?? ''} onChange={(x) => save(key, x)} items={items} />
      </View>
    </Row>
  );
  return (
    <Section title="Conversations" right={msg ? <Txt v="label" weight="400" tone="ok">{msg}</Txt> : null}>
      <Card pad={false}>
        {num('notes_quiet_minutes', 'Quiet minutes before a conversation is over', 'Silence this long ends it, unless the subject changed sooner.')}
        {num('notes_min_words', 'Fewest words for notes', 'Shorter conversations keep a transcript but get no notes.')}
        {choice('notes_model', 'Notes written by', MODELS)}
        {choice('research_delivery', 'Finished research goes to (once actions are on)', DELIVERY)}
        {num('speaker_match_threshold', 'How alike a voice must be to be named', 'From 0.3 to 0.95.', true)}
      </Card>
      <ErrorLine error={act.error} />
    </Section>
  );
}
