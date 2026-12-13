import { useLocalSearchParams } from 'expo-router';
import { useEffect, useState } from 'react';
import { Switch, View } from 'react-native';

import { Api, useAction, useLoad } from '../../data/api';
import { Button, Card, Field, HStack, Row, Section, Txt, VStack, space, useTheme } from '../../ui';
import { ErrorLine } from '../common/HubGate';
import { ensurePermission, remindersOn, remindersSupported, setRemindersOn } from '../notifications/reminders';

/** One context box: the text, how much of the cap it uses, and Save. Over the cap cannot be saved. */
function ContextEditor({ initial, cap, label, placeholder, onSave, onCancel }: {
  initial: string; cap: number; label: string; placeholder: string; onSave: (text: string) => Promise<boolean>; onCancel?: () => void;
}) {
  const [text, setText] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const over = text.length > cap;
  return (
    <VStack gap={space.s}>
      <Field multiline value={text} onChangeText={(x) => { setText(x); setSaved(false); }} placeholder={placeholder} accessibilityLabel={label} style={{ minHeight: 110 }} />
      <HStack wrap>
        <Txt v="label" weight="400" tone={over ? 'bad' : 'faint'} num>{text.length} / {cap}{over ? ' · too long' : ''}</Txt>
        <View style={{ flex: 1 }} />
        {saved ? <Txt v="label" weight="400" tone="ok">Saved.</Txt> : null}
        {onCancel ? <Button size="s" variant="quiet" label="Close" onPress={onCancel} /> : null}
        <Button size="s" variant="primary" label="Save" busy={busy} disabled={over || text === initial}
          onPress={async () => { setBusy(true); const ok = await onSave(text); setBusy(false); setSaved(ok); }} />
      </HStack>
    </VStack>
  );
}

/** What the agent should always know about Jack, and what it should know about each project. */
export function ContextSections() {
  const { area: focus } = useLocalSearchParams<{ area?: string }>();
  const { data, error, reload } = useLoad((api) => api.context(), 'context');
  const act = useAction();
  const [picked, setOpen] = useState<string | null | undefined>(undefined);
  const open = picked === undefined ? focus ?? null : picked;
  const save = (f: (a: Api) => Promise<unknown>) => act.run(f, reload);
  if (!data) return error ? <ErrorLine error={error} /> : null;
  const names = Object.keys(data.areas).sort((a, b) => Number(!!data.areas[b]) - Number(!!data.areas[a]) || a.localeCompare(b));
  return (
    <>
      <Section title="About me" hint="Shared with the AI every time it listens, writes notes or answers through MCP. Who you are, your work, the people around you.">
        <ContextEditor initial={data.about} cap={data.caps.about} label="About me" placeholder="e.g. I run a bakery in Springfield and build Beacon on the side."
          onSave={(about) => save((a) => a.saveContext({ about }))} />
        <ErrorLine error={act.error} />
      </Section>
      <Section title="Project context" hint="Extra background for one project. The AI sees it under that project's name. Open a project's settings from its heading in Actions.">
        <Card pad={false}>
          {names.map((name, i) => (
            <Row key={name} last={i === names.length - 1}>
              <VStack gap={space.s}>
                <HStack gap={space.m}>
                  <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
                    <Txt weight="500" numberOfLines={1}>{name}</Txt>
                    <Txt v="small" tone={data.areas[name] ? 'muted' : 'faint'} numberOfLines={open === name ? undefined : 1}>{data.areas[name] || 'No context yet'}</Txt>
                  </View>
                  <Button size="s" variant={open === name ? 'selected' : 'secondary'} label={open === name ? 'Close' : 'Edit'} a11yLabel={`Edit ${name} context`} onPress={() => setOpen(open === name ? null : name)} />
                </HStack>
                {open === name ? (
                  <ContextEditor initial={data.areas[name]} cap={data.caps.area} label={`${name} context`}
                    placeholder="e.g. bakery Jack is launching in Springfield, partner is Nora" onSave={(text) => save((a) => a.saveContext({ areas: { [name]: text } }))} />
                ) : null}
              </VStack>
            </Row>
          ))}
        </Card>
      </Section>
    </>
  );
}

/** iPhone only: a morning reminder for each follow-up. Off here stops them all. */
export function ReminderSwitch() {
  const t = useTheme();
  const [on, setOn] = useState<boolean | null>(null);
  const [allowed, setAllowed] = useState(true);
  useEffect(() => { remindersOn().then(setOn); }, []);
  if (!remindersSupported || on === null) return null;
  const flip = async (v: boolean) => {
    setOn(v);
    await setRemindersOn(v);
    if (v) setAllowed(await ensurePermission());
  };
  return (
    <Section title="Reminders">
      <Card pad={false}>
        <Row last>
          <HStack gap={space.m}>
            <View style={{ flex: 1 }}>
              <Txt>Remind me on the day a follow-up is due</Txt>
              <Txt v="label" weight="400" tone="faint">A notification at 9:00 on each due date, set up on this iPhone.</Txt>
            </View>
            <Switch value={on} onValueChange={flip} accessibilityLabel="Reminders" trackColor={{ true: t.acc }} />
          </HStack>
        </Row>
      </Card>
      {!allowed ? <Txt v="small" tone="warn">Notifications are off for this app. Turn them on in iOS Settings.</Txt> : null}
    </Section>
  );
}
