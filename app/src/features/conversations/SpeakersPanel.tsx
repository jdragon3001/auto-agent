import { useState } from 'react';
import { Platform, View } from 'react-native';

import { useAction, useApi } from '../../data/api';
import type { Conversation, Speaker } from '../../data/types';
import { Avatar, Button, Card, Empty, Field, HStack, Txt, VStack, space } from '../../ui';
import { ErrorLine } from '../common/HubGate';

const how = (sp: Speaker) =>
  sp.named_by === 'jack' ? 'named by you' : sp.named_by === 'dictation' ? 'learned from your dictation'
    : sp.named_by === 'call' ? 'the only voice on your side of the call'
    : sp.name ? `recognized (${Math.round((sp.score ?? 0) * 100)}% match)` : sp.score ? `closest known voice ${Math.round(sp.score * 100)}%` : 'not recognized';

/** Who spoke: voices told apart on the Mac. Naming one teaches the hub that person's voice. */
export function SpeakersPanel({ c, onChange }: { c: Conversation; onChange: () => void }) {
  if (!c.speakers.length) {
    const why = c.stream.startsWith('phone_room')
      ? 'Speakers not separated: the iPhone hadn’t sent its audio for this conversation. It sends audio only while the AutoAgent app is listening.'
      : c.speakers_error ? `Speakers not separated: ${c.speakers_error}` : c.state === 'open' ? 'Listening for voices. They show up after about a minute of talk.' : 'No voices were told apart in this conversation.';
    return <Empty text={why} />;
  }
  const live = c.speakers.some((sp) => sp.live);
  return (
    <VStack gap={10}>
      <Txt v="small" tone="muted" style={{ marginBottom: space.s }}>
        {live ? 'A first pass while people are still talking. It’s worked out again, more exactly, once the conversation is over; then you can name the voices.' : <>Told apart by voice on the Mac, from the microphone that heard most of it. Name a voice once and it’s recognized from then on; then rewrite the notes.</>}
      </Txt>
      {c.speakers.map((sp, i) => <SpeakerRow key={sp.cluster} c={c} sp={sp} index={i} onChange={onChange} />)}
    </VStack>
  );
}

function SpeakerRow({ c, sp, index, onChange }: { c: Conversation; sp: Speaker; index: number; onChange: () => void }) {
  const api = useApi();
  const act = useAction();
  const [name, setName] = useState('');
  const [playing, setPlaying] = useState(false);
  const save = (body: { name?: string | null; me?: boolean }) => act.run((a) => a.nameSpeaker(c.id, sp.cluster, body), () => { setName(''); onChange(); });

  async function hear() {
    if (!api || Platform.OS !== 'web') return;
    try {
      setPlaying(true);
      const url = URL.createObjectURL(await api.clip(c.id, sp.cluster));
      const audio = new Audio(url);
      audio.onended = () => { URL.revokeObjectURL(url); setPlaying(false); };
      await audio.play();
    } catch {
      setPlaying(false);
    }
  }

  return (
    <Card style={{ gap: space.m }}>
      <HStack gap={space.m}>
        <Avatar text={sp.name || String(index + 1)} tone={sp.name ? 'acc' : 'warn'} size={32} />
        <View style={{ flex: 1, minWidth: 0 }}>
          <Txt weight="600">{sp.label}</Txt>
          <Txt v="label" weight="400" tone="faint" num>{Math.round(sp.seconds)} s · {how(sp)}</Txt>
        </View>
        {sp.clip && Platform.OS === 'web' ? <Button icon="play" label={playing ? 'Playing' : 'Hear 5 s'} onPress={hear} disabled={playing} /> : null}
      </HStack>
      {sp.live ? null : <HStack wrap>
        <Button label="This is me" onPress={() => save({ me: true })} />
        <Field value={name} onChangeText={setName} placeholder="Who is this?" style={{ width: 160 }} onSubmitEditing={() => name.trim() && save({ name: name.trim() })} />
        <Button label="Save name" disabled={!name.trim()} onPress={() => save({ name: name.trim() })} />
        {sp.name ? <Button variant="quiet" label="Not them" onPress={() => save({ name: null })} /> : null}
      </HStack>}
      <ErrorLine error={act.error} />
    </Card>
  );
}
