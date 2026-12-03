import { HubConfig } from './config';

export type Detection = {
  id: number;
  event_ts: number;
  source: string;
  thread_name: string | null;
  speaker: string;
  event_text: string;
  verdict: string | null;
  data: {
    intent_type: string;
    owner: string;
    quote: string;
    interpreted_intent: string;
    ai_can_help: string;
    action: string;
    tools_needed: string[];
    agent_prompt: string;
    urgency: string;
    confidence: number;
  };
};

export type Task = {
  id: number;
  title: string;
  owner: string;
  intent_type: string;
  thread_name: string | null;
  status: 'open' | 'done' | 'dismissed';
  watch: string[];
  created_at: number;
  resolved_at: number | null;
  resolved_by: string | null;
  evidence: string | null;
  outcome: string | null;
  source_text: string;
  source_speaker: string;
};

export type Stats = {
  events: number;
  pending: number;
  detections: number;
  run_errors: number;
  events_by_source: Record<string, number>;
  detections_by_action: Record<string, number>;
  tools_needed: Record<string, number>;
  health?: Record<string, { ok: boolean; error?: string; hint?: string; backend?: string }>;
};

async function call<T>(cfg: HubConfig, path: string, init?: RequestInit, timeoutMs = 10000): Promise<T> {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetch(cfg.url + path, {
      ...init,
      signal: ctl.signal,
      headers: { Authorization: `Bearer ${cfg.token}`, 'Content-Type': 'application/json' },
    });
    if (r.status === 401) throw new Error('Hub rejected the token');
    if (!r.ok) throw new Error(`Hub error ${r.status}`);
    return (await r.json()) as T;
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw new Error('Hub not reachable (is the Mac on and Tailscale connected?)');
    throw e;
  } finally {
    clearTimeout(t);
  }
}

export const hub = {
  health: (cfg: HubConfig) => call<{ ok: boolean }>(cfg, '/api/health', undefined, 6000),
  stats: (cfg: HubConfig) => call<Stats>(cfg, '/api/stats'),
  detections: (cfg: HubConfig, minConf: number) => call<Detection[]>(cfg, `/api/detections?limit=300&min_conf=${minConf}`),
  tasks: (cfg: HubConfig, status: 'open' | 'done') => call<Task[]>(cfg, `/api/tasks?status=${status}&limit=200`),
  setTask: (cfg: HubConfig, id: number, status: 'open' | 'done' | 'dismissed') =>
    call<{ ok: boolean }>(cfg, `/api/tasks/${id}`, { method: 'POST', body: JSON.stringify({ status }) }),
  label: (cfg: HubConfig, id: number, verdict: 'correct' | 'wrong' | 'partly') =>
    call<{ id: number }>(cfg, `/api/detections/${id}/label`, { method: 'POST', body: JSON.stringify({ verdict }) }),
};
