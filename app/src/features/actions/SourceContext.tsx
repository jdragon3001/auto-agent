import { View } from 'react-native';

import { useLoad } from '../../data/api';
import { clock } from '../../data/format';
import { Card, Txt, space, useTheme } from '../../ui';

/** The messages around the line an action came from, with that line marked. Shows nothing for actions that came from speech. */
export function SourceContext({ taskId }: { taskId: number }) {
  const t = useTheme();
  const { data, error } = useLoad((api) => api.taskContext(taskId), `ctx-${taskId}`);
  if (error) return null;
  if (!data) return <Txt v="small" tone="faint">Loading the thread…</Txt>;
  return (
    <Card pad={false}>
      {data.thread_name ? <Txt v="label" tone="faint" style={{ padding: space.m, paddingBottom: 4 }}>{data.thread_name}</Txt> : null}
      {data.messages.map((m) => {
        const hit = m.id === data.highlight_id;
        return (
          <View key={m.id} testID={hit ? 'source-hit' : undefined}
            style={{ paddingVertical: 6, paddingHorizontal: space.m, backgroundColor: hit ? t.accBg : 'transparent', borderLeftWidth: 3, borderLeftColor: hit ? t.acc : 'transparent' }}>
            <Txt v="label" weight="400" tone="faint" num>{m.speaker === 'me' ? 'You' : m.speaker} · {clock(m.ts)}</Txt>
            <Txt v="small" weight={hit ? '600' : '400'} selectable>{m.text}</Txt>
          </View>
        );
      })}
    </Card>
  );
}
