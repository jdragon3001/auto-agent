export type Health = Record<string, { ok: boolean; error?: string; hint?: string; model?: string; backend?: string }>;
export type Device = { state: string; app_state?: string; seconds_ago: number; wantListening?: boolean; segments?: number; sent?: number; queued?: number; error?: string | null };
export type Stats = {
  events: number; pending: number; detections: number; run_errors: number;
  events_by_source: Record<string, number>; detections_by_action: Record<string, number>; tools_needed: Record<string, number>;
  tasks: Partial<Record<'open' | 'done' | 'dismissed', number>>; health: Health; devices: Record<string, Device>;
};

export type DetData = {
  intent_type: string; owner: string; quote: string; interpreted_intent: string; action: string; area?: string;
  action_summary?: string; tools_needed: string[]; agent_prompt: string; urgency: string; confidence: number;
};
export type Verdict = 'correct' | 'partly' | 'wrong';
export type Rating = 'want' | 'dont_want' | null;

export type Task = {
  id: number; detection_id: number; thread_name: string | null; title: string; owner: string; status: 'open' | 'done' | 'dismissed';
  created_at: number; resolved_at: number | null; resolved_by: string | null; evidence: string | null; outcome: string | null;
  action: string | null; action_summary: string | null; agent_prompt: string | null; rating: Rating; rating_note: string | null;
  area: string | null; conversation_id: number | null; source_text: string; source_speaker: string; source: string;
  det_data: DetData; verdict: Verdict | null; label_note: string | null;
};

export type Detection = {
  id: number; event_ts: number; source: string; thread_name: string | null; speaker: string; event_text: string;
  verdict: Verdict | null; label_note: string | null; data: DetData;
};

export type Brief = {
  status: string;
  data: null | {
    verdict: string; project: string; project_confidence: number; resolved_intent: string; summary: string;
    key_facts: { fact: string; source: string }[]; open_questions: string[]; refined_agent_prompt: string; sources_consulted: string[];
  };
  meta: { model?: string; cost_usd?: number; latency_ms?: number; error?: string };
};

export type CatalogEntry = { type: 'action' | 'area'; name: string; description: string; status: 'approved' | 'proposed' | 'rejected'; n: number; want: number; dont_want: number };

export type Topic = {
  id: number; title: string; state: 'active' | 'waiting' | 'closed' | string; status: string; waiting_on: string; waiting_since: number | null;
  nudge_action: string; nudge_rating: Rating; nudge_due: boolean; outcome: string; people: string[]; threads: string[];
  updated_at: number; actions: { action_summary: string | null; title: string; status: string }[];
};

export type Notes = {
  id: number; prompt_id: number | null; model: string; created_at: number; title: string; kind: string; summary: string; notes: string;
  highlights: { quote: string; why: string }[]; people: string[]; grade: { verdict: 'good' | 'bad'; note: string } | null;
};
export type ConvLink = { id: number; title: string; start_ts: number };
export type ConvState = 'open' | 'closing' | 'short' | 'queued' | 'writing' | 'noted' | 'failed';
export type ConversationRow = {
  id: number; stream: string; start_ts: number; end_ts: number; state: ConvState; stale: number; error: string | null; title: string | null;
  words: number; dictated_words: number; dictated_to: string[]; label: string; closes_at: number | null; notes: Notes | null; continues: ConvLink | null; n_actions: number;
};
export type Speaker = { cluster: string; name: string | null; label: string; seconds: number; score: number | null; named_by: string | null; clip: boolean };
export type Line = { id: number; ts: number; text: string; cluster: string | null; speaker: string; to_agent: string | null };
export type Conversation = ConversationRow & {
  speakers_error: string | null; continued_by: ConvLink[]; speakers: Speaker[]; transcript: Line[]; versions: Notes[];
  actions: { id: number; title: string; action: string; action_summary: string | null; status: string }[];
  topics: { id: number; title: string; state: string; status: string }[];
};

export type FeedEvent = { id: number; source: string; thread_name: string | null; speaker: string; text: string; ts: number };
export type Prompt = { body: string; id: number | null; default: string; versions: { id: number; body: string; note: string; created_at: number }[] };
export type Voice = { id: number; name: string; is_me: number; prints: number; seconds: number };
export type Settings = Record<string, string>;
