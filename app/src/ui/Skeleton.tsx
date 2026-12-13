import { useEffect, useState } from 'react';
import { AccessibilityInfo, Animated, View } from 'react-native';

import { useGutter } from './List';
import { space, useTheme } from './theme';

/** A grey bar that breathes while content loads; still when the person asked for less motion. */
export function Skeleton({ width = '100%', height = 12 }: { width?: number | `${number}%`; height?: number }) {
  const t = useTheme();
  const [v] = useState(() => new Animated.Value(0.55));
  const [still, setStill] = useState(false);
  useEffect(() => { AccessibilityInfo.isReduceMotionEnabled().then(setStill).catch(() => setStill(false)); }, []);
  useEffect(() => {
    if (still) { v.setValue(0.7); return; }
    const loop = Animated.loop(Animated.sequence([
      Animated.timing(v, { toValue: 1, duration: 800, useNativeDriver: false }),
      Animated.timing(v, { toValue: 0.55, duration: 800, useNativeDriver: false }),
    ]));
    loop.start();
    return () => loop.stop();
  }, [still, v]);
  return <Animated.View style={{ width, height, borderRadius: 4, backgroundColor: t.edge, opacity: v }} />;
}

/** Placeholder rows shaped like a list's rows: what a list shows before its first load. */
export function ListSkeleton({ rows = 6, lines = 2 }: { rows?: number; lines?: number }) {
  const t = useTheme();
  const g = useGutter();
  return (
    <View accessibilityLabel="Loading" accessibilityRole="progressbar">
      {Array.from({ length: rows }, (_, i) => (
        <View key={i} style={{ paddingHorizontal: g, paddingVertical: 12, gap: space.s, borderBottomWidth: 1, borderBottomColor: t.line }}>
          <Skeleton width={i % 3 === 0 ? '70%' : i % 3 === 1 ? '85%' : '55%'} height={14} />
          {Array.from({ length: lines - 1 }, (_, j) => <Skeleton key={j} width={j === lines - 2 ? (i % 2 ? '40%' : '60%') : '90%'} />)}
        </View>
      ))}
    </View>
  );
}
