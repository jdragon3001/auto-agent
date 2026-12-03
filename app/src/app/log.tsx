import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { FlatList, Pressable, RefreshControl, StyleSheet, Text, View } from 'react-native';

import { Detection, hub, Stats } from '../lib/hub';
import { useHub } from '../lib/HubContext';
import { TaskList } from '../lib/TaskList';
import { useTheme } from '../lib/theme';

const CONF_LEVELS = [0, 0.5, 0.7];

export default function LogScreen() {
  const t = useTheme();
  const { config } = useHub();
  const [items, setItems] = useState<Detection[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [minConf, setMinConf] = useState(0.5);
  const [view, setView] = useState<'tasks' | 'detections'>('tasks');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    if (!config) return;
    setLoading(true);
    try {
      const [d, s] = await Promise.all([hub.detections(config, minConf), hub.stats(config)]);
      setItems(d);
      setStats(s);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, [config, minConf]);

  useFocusEffect(useCallback(() => { load(); }, [load]));

  async function label(id: number, verdict: 'correct' | 'wrong' | 'partly') {
    if (!config) return;
    setItems((xs) => xs.map((x) => (x.id === id ? { ...x, verdict } : x)));
    try { await hub.label(config, id, verdict); } catch (e) { setError((e as Error).message); }
  }

  if (!config) {
    return <View style={[styles.center, { backgroundColor: t.bg }]}><Text style={{ color: t.muted }}>Pair with the hub in Setup.</Text></View>;
  }

  return (
    <FlatList
      style={{ backgroundColor: t.bg }}
      contentContainerStyle={{ padding: 12, gap: 10 }}
      data={view === 'detections' ? items : []}
      keyExtractor={(d) => String(d.id)}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={load} />}
      ListHeaderComponent={
        <View style={{ gap: 8 }}>
          {error ? <Text style={{ color: t.bad }}>{error}</Text> : null}
          {stats?.health
            ? Object.entries(stats.health).filter(([, h]) => !h.ok).map(([name, h]) => (
                <Text key={name} style={{ color: t.bad }}>Hub {name} problem: {h.error}{h.hint ? ` (${h.hint})` : ''}</Text>
              ))
            : null}
          <View style={styles.row}>
            {(['tasks', 'detections'] as const).map((v) => (
              <Pressable key={v} onPress={() => setView(v)} style={[styles.chip, { borderColor: v === view ? t.accent : t.line }]}>
                <Text style={{ color: v === view ? t.accent : t.text, fontWeight: '600' }}>{v === 'tasks' ? 'Tasks' : 'Detections'}</Text>
              </Pressable>
            ))}
          </View>
          {view === 'tasks' ? <TaskList /> : null}
          {stats ? (
            <Text style={{ color: t.muted }}>
              {stats.events} captured · {stats.detections} detections · {stats.pending} pending
              {stats.run_errors ? ` · ${stats.run_errors} classifier errors` : ''}
            </Text>
          ) : null}
          {view === 'detections' ? <View style={styles.row}>
            <Text style={{ color: t.muted }}>Min confidence</Text>
            {CONF_LEVELS.map((c) => (
              <Pressable key={c} onPress={() => setMinConf(c)}
                style={[styles.chip, { borderColor: c === minConf ? t.accent : t.line }]}>
                <Text style={{ color: c === minConf ? t.accent : t.text }}>{c}</Text>
              </Pressable>
            ))}
          </View> : null}
        </View>
      }
      ListEmptyComponent={!loading && view === 'detections' ? <Text style={{ color: t.muted }}>No detections yet.</Text> : undefined}
      renderItem={({ item: d }) => (
        <View style={[styles.card, { backgroundColor: t.card, borderColor: t.line, opacity: d.data.confidence < 0.5 ? 0.7 : 1 }]}>
          <Text style={[styles.meta, { color: t.muted }]}>
            {new Date(d.event_ts * 1000).toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}
            {'  ·  '}{d.source}{d.thread_name ? `  ·  ${d.thread_name}` : ''}
          </Text>
          <Text style={[styles.meta, { color: t.accent }]}>
            {d.data.intent_type} → {d.data.action}  ·  {d.data.confidence.toFixed(2)}
          </Text>
          <Text style={{ color: t.muted, fontStyle: 'italic' }}>{d.speaker}: “{d.data.quote}”</Text>
          <Text style={{ color: t.text, fontWeight: '600' }}>{d.data.interpreted_intent}</Text>
          {d.data.tools_needed.length ? (
            <Text style={[styles.meta, { color: t.muted }]}>tools: {d.data.tools_needed.join(', ')}</Text>
          ) : null}
          <View style={styles.row}>
            {(['correct', 'partly', 'wrong'] as const).map((v) => (
              <Pressable key={v} onPress={() => label(d.id, v)} accessibilityRole="button"
                style={[styles.chip, { borderColor: d.verdict === v ? (v === 'correct' ? t.ok : v === 'wrong' ? t.bad : t.warn) : t.line }]}>
                <Text style={{ color: t.text }}>{v === 'correct' ? '✓ right' : v === 'wrong' ? '✗ noise' : '~ partly'}</Text>
              </Pressable>
            ))}
          </View>
        </View>
      )}
    />
  );
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  card: { borderWidth: 1, borderRadius: 12, padding: 12, gap: 4 },
  meta: { fontSize: 12 },
  row: { flexDirection: 'row', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginTop: 4 },
  chip: { borderWidth: 1, borderRadius: 999, paddingVertical: 4, paddingHorizontal: 10 },
});
