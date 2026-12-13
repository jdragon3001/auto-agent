import { View } from 'react-native';

import { clock } from '../../data/format';
import type { Line } from '../../data/types';
import { Avatar, Badge, Empty, HStack, Txt, space } from '../../ui';

const TONES = ['acc', 'warn', 'ok', 'bad', 'muted'] as const;
const who = (s: string) => (s === 'me' ? 'You' : s === 'mic' ? 'Microphone' : s);

/** The transcript as a conversation: consecutive lines from one voice sit together under its name. */
export function Transcript({ lines, live }: { lines: Line[]; live?: boolean }) {
  if (!lines.length) return <Empty text={live ? 'Listening… words appear here as they are spoken.' : 'No transcript.'} />;
  const order: string[] = [];
  const groups: { speaker: string; agent: string | null; ts: number; lines: string[] }[] = [];
  for (const l of lines) {
    if (!order.includes(l.speaker)) order.push(l.speaker);
    const g = groups[groups.length - 1];
    if (g && g.speaker === l.speaker && g.agent === l.to_agent && l.ts - g.ts < 180) g.lines.push(l.text);
    else groups.push({ speaker: l.speaker, agent: l.to_agent, ts: l.ts, lines: [l.text] });
  }
  return (
    <View style={{ gap: 18 }}>
      {groups.map((g, i) => (
        <HStack key={i} align="flex-start" gap={space.m}>
          <Avatar text={who(g.speaker)} tone={TONES[order.indexOf(g.speaker) % TONES.length]} />
          <View style={{ flex: 1, minWidth: 0 }}>
            <HStack wrap gap={8} align="baseline">
              <Txt v="small" weight="600">{who(g.speaker)}</Txt>
              <Txt v="label" weight="400" tone="faint" num>{clock(g.ts)}</Txt>
              {g.agent ? <Badge label={`Dictated to ${g.agent}`} /> : null}
            </HStack>
            {g.lines.map((text, k) => <Txt key={k} tone={g.agent ? 'muted' : 'text'} style={{ marginTop: 2 }} selectable>{text}</Txt>)}
          </View>
        </HStack>
      ))}
    </View>
  );
}
