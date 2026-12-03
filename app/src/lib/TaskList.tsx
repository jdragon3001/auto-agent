import { useCallback, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { useFocusEffect } from 'expo-router';

import { hub, Task } from './hub';
import { useHub } from './HubContext';
import { useTheme } from './theme';

const when = (ts: number | null) =>
  ts ? new Date(ts * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : '';

/** Open tasks, and tasks the hub closed on its own (with the reply that closed them). */
export function TaskList() {
  const t = useTheme();
  const { config } = useHub();
  const [open, setOpen] = useState<Task[]>([]);
  const [done, setDone] = useState<Task[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!config) return;
    try {
      const [o, d] = await Promise.all([hub.tasks(config, 'open'), hub.tasks(config, 'done')]);
      setOpen(o);
      setDone(d);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [config]);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  async function set(task: Task, status: 'done' | 'dismissed' | 'open') {
    if (!config) return;
    try { await hub.setTask(config, task.id, status); await load(); } catch (e) { setError((e as Error).message); }
  }

  const card = [styles.card, { backgroundColor: t.card, borderColor: t.line }];
  return (
    <View style={{ gap: 10 }}>
      {error ? <Text style={{ color: t.bad }}>{error}</Text> : null}
      <Text style={[styles.h, { color: t.text }]}>Open ({open.length})</Text>
      {open.map((x) => (
        <View key={x.id} style={card}>
          <Text style={[styles.meta, { color: t.muted }]}>{when(x.created_at)} · {x.thread_name} · {x.intent_type}</Text>
          <Text style={{ color: t.text, fontWeight: '600' }}>{x.title}</Text>
          <Text style={[styles.meta, { color: t.muted }]}>{x.source_speaker}: “{x.source_text.slice(0, 160)}”</Text>
          <View style={styles.row}>
            <Chip label="✓ done" onPress={() => set(x, 'done')} />
            <Chip label="✗ dismiss" onPress={() => set(x, 'dismissed')} />
          </View>
        </View>
      ))}
      <Text style={[styles.h, { color: t.text }]}>Done ({done.length})</Text>
      {done.slice(0, 50).map((x) => (
        <View key={x.id} style={card}>
          <Text style={[styles.meta, { color: t.ok }]}>✓ {when(x.resolved_at)} · closed by {x.resolved_by === 'user' ? 'you' : 'autoagent'}</Text>
          <Text style={{ color: t.text, fontWeight: '600' }}>{x.outcome || x.title}</Text>
          {x.evidence ? <Text style={[styles.meta, { color: t.muted }]}>“{x.evidence}”</Text> : null}
          <View style={styles.row}><Chip label="↺ reopen" onPress={() => set(x, 'open')} /></View>
        </View>
      ))}
    </View>
  );
}

function Chip({ label, onPress }: { label: string; onPress: () => void }) {
  const t = useTheme();
  return (
    <Pressable onPress={onPress} accessibilityRole="button" style={[styles.chip, { borderColor: t.line }]}>
      <Text style={{ color: t.text }}>{label}</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  h: { fontSize: 16, fontWeight: '700', marginTop: 4 },
  card: { borderWidth: 1, borderRadius: 12, padding: 12, gap: 4 },
  meta: { fontSize: 12 },
  row: { flexDirection: 'row', gap: 8, marginTop: 4 },
  chip: { borderWidth: 1, borderRadius: 999, paddingVertical: 4, paddingHorizontal: 10 },
});
