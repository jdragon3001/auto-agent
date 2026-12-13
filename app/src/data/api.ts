import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AppState } from 'react-native';

import { HubConfig } from '../lib/config';
import { useHub } from '../lib/HubContext';
import type {
  AgentContext, Brief, CatalogEntry, Conversation, ConversationRow, Detection, Due, FeedEvent, Ideas, LineBatch, LiveItem, Prompt, Rating, Settings, Stats, Task, TaskContext, Topic, Verdict, Voice,
} from './types';

async function call<T>(cfg: HubConfig, path: string, init?: { method?: string; body?: unknown }, timeoutMs = 15000): Promise<T> {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetch(cfg.url + path, {
      method: init?.method ?? (init?.body !== undefined ? 'POST' : 'GET'),
      body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
      signal: ctl.signal,
      headers: { Authorization: `Bearer ${cfg.token}`, 'Content-Type': 'application/json' },
    });
    if (r.status === 401) throw new Error('The hub rejected the token. Open the link the hub printed again.');
    if (!r.ok) {
      const detail = await r.json().then((j) => j.detail).catch(() => null);
      throw new Error(detail ? String(detail) : `Hub error ${r.status}`);
    }
    return (await r.json()) as T;
  } catch (e) {
    // A timeout or a network failure (no route, unknown host) both mean the Mac can't be reached.
    if ((e as Error).name === 'AbortError' || e instanceof TypeError) throw new Error("Can't reach your Mac. Check that it's on and Tailscale is connected.");
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

/** Every call the app makes to the hub. */
export function makeApi(cfg: HubConfig) {
  const get = <T,>(p: string, timeout?: number) => call<T>(cfg, p, undefined, timeout);
  const post = <T = { ok: boolean },>(p: string, body: unknown = {}) => call<T>(cfg, p, { body });
  return {
    cfg,
    health: () => get<{ ok: boolean }>('/api/health', 6000),
    stats: () => get<Stats>('/api/stats'),
    events: (limit = 200) => get<FeedEvent[]>(`/api/events?limit=${limit}`),
    conversations: (limit = 100, medium: 'all' | 'spoken' | 'text' = 'all') => get<ConversationRow[]>(`/api/conversations?limit=${limit}&medium=${medium}`),
    conversation: (id: number) => get<Conversation>(`/api/conversations/${id}`),
    live: () => get<{ live: LiveItem[] }>('/api/conversations/live', 6000),
    lines: (id: number, after: number) => get<LineBatch>(`/api/conversations/${id}/lines?after=${after}`, 8000),
    taskContext: (id: number) => get<TaskContext>(`/api/tasks/${id}/context?before=10&after=10`),
    rewrite: (id: number) => post(`/api/conversations/${id}/rewrite`),
    nameSpeaker: (id: number, cluster: string, body: { name?: string | null; me?: boolean }) => post(`/api/conversations/${id}/speakers/${cluster}`, body),
    clip: async (id: number, cluster: string) => {
      const r = await fetch(`${cfg.url}/api/conversations/${id}/speakers/${cluster}/clip`, { headers: { Authorization: `Bearer ${cfg.token}` } });
      if (!r.ok) throw new Error('That clip is gone.');
      return r.blob();
    },
    grade: (notesId: number, verdict: 'good' | 'bad' | null, note: string) => post('/api/grades', { subject: 'notes', subject_id: notesId, verdict, note }),
    tasks: (status: 'open' | 'done' | 'dismissed') => get<Task[]>(`/api/tasks?status=${status}&limit=1000`),
    setTask: (id: number, status: 'open' | 'done' | 'dismissed') => post(`/api/tasks/${id}`, { status }),
    setDue: (id: number, due: string | null) => post(`/api/tasks/${id}`, { due }),
    due: (today: string) => get<Due>(`/api/tasks/due?today=${today}`),
    upcoming: (today: string, days = 60) => get<Task[]>(`/api/tasks/upcoming?today=${today}&days=${days}`),
    ideas: () => get<Ideas>('/api/actions/ideas?status=open'),
    context: () => get<AgentContext>('/api/context'),
    saveContext: (body: { about?: string; areas?: Record<string, string> }) => post<{ ok: boolean }>('/api/context', body),
    rate: (id: number, rating: Rating, note: string) => post(`/api/tasks/${id}/rate`, { rating, note }),
    detections: (minConf: number) => get<Detection[]>(`/api/detections?limit=300&min_conf=${minConf}&untasked=true`),
    label: (detId: number, verdict: Verdict, note: string | null) => post<{ id: number }>(`/api/detections/${detId}/label`, { verdict, note }),
    brief: (detId: number) => get<Brief>(`/api/briefs/${detId}`),
    topics: (state: 'open' | 'closed') => get<Topic[]>(`/api/topics?state=${state}${state === 'closed' ? '&limit=50' : ''}`),
    setTopic: (id: number, state: 'active' | 'closed') => post(`/api/topics/${id}`, { state }),
    rateNudge: (id: number, rating: Rating) => post(`/api/topics/${id}/nudge_rating`, { rating }),
    catalog: () => get<CatalogEntry[]>('/api/catalog'),
    decide: (body: { type: 'action' | 'area'; name: string; status: 'approved' | 'rejected'; description?: string }) => post('/api/catalog', body),
    prompt: () => get<Prompt>('/api/prompts/notes'),
    savePrompt: (body: string, note: string) => post<{ id: number }>('/api/prompts/notes', { body, note }),
    settings: () => get<Settings>('/api/settings'),
    saveSetting: (key: string, value: string) => post<Settings>('/api/settings', { [key]: value }),
    voices: () => get<Voice[]>('/api/voices'),
    forgetVoice: (id: number) => call(cfg, `/api/voices/${id}`, { method: 'DELETE' }),
  };
}
export type Api = ReturnType<typeof makeApi>;

export function useApi(): Api | null {
  const { config } = useHub();
  return useMemo(() => (config ? makeApi(config) : null), [config]);
}

/**
 * Load something from the hub when the screen is shown, and again every `poll` ms while it stays
 * shown and the app is in front. `key` names what is loaded: when it changes, the old value is
 * dropped. `reload` refetches now; `data` stays while a refetch is running.
 */
export function useLoad<T>(fn: (api: Api) => Promise<T>, key: string, poll = 0) {
  const api = useApi();
  const [state, setState] = useState<{ key: string; data: T | null; error: string | null }>({ key, data: null, error: null });
  const [loading, setLoading] = useState(false);
  const fnRef = useRef(fn);
  const seq = useRef(0);
  useEffect(() => { fnRef.current = fn; });
  const reload = useCallback(async () => {
    if (!api) return;
    const mine = ++seq.current;
    setLoading(true);
    try {
      const data = await fnRef.current(api);
      if (mine === seq.current) setState({ key, data, error: null });
    } catch (e) {
      if (mine === seq.current) setState((s) => ({ key, data: s.key === key ? s.data : null, error: (e as Error).message }));
    } finally {
      if (mine === seq.current) setLoading(false);
    }
  }, [api, key]);
  useFocusEffect(useCallback(() => {
    reload();
    if (!poll) return;
    const id = setInterval(() => {
      const hidden = typeof document !== 'undefined' && document.hidden;
      if (!hidden && AppState.currentState === 'active') reload();
    }, poll);
    return () => clearInterval(id);
  }, [reload, poll]));
  const fresh = state.key === key;
  return { data: fresh ? state.data : null, error: fresh ? state.error : null, loading, reload };
}

/** Run a change on the hub, then refresh; errors come back as text for a Notice. */
export function useAction() {
  const api = useApi();
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async (f: (api: Api) => Promise<unknown>, after?: () => unknown) => {
    if (!api) return false;
    try {
      await f(api);
      setError(null);
      await after?.();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    }
  }, [api]);
  return { run, error };
}
