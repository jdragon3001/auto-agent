import type { BadgeTone } from '../../ui';
import type { ConversationRow } from '../../data/types';

const STATE_TEXT: Record<string, string> = {
  closing: 'Ending', open: 'In progress', short: 'Too short for notes', queued: 'Notes queued', writing: 'Writing notes',
  noted: 'Notes', failed: 'Notes failed',
};
const TONE: Record<string, BadgeTone> = { noted: 'ok', open: 'warn', closing: 'warn', queued: 'warn', writing: 'warn', failed: 'bad', short: 'neutral' };

export const stateLabel = (c: Pick<ConversationRow, 'state'>) => STATE_TEXT[c.state] ?? c.state;
export const stateTone = (c: Pick<ConversationRow, 'state'>) => TONE[c.state] ?? 'neutral';

/** The full sentence for where a conversation's notes stand. */
export function statusLine(c: Pick<ConversationRow, 'state' | 'closes_at' | 'stale' | 'error'> & { hasNotes: boolean }) {
  if (c.state === 'open') {
    const left = c.closes_at ? Math.max(0, Math.round((c.closes_at - Date.now() / 1000) / 60)) : null;
    if (left === null) return c.hasNotes ? 'Talk picked back up' : 'In progress';
    return c.hasNotes ? `Talk picked back up · notes rewritten after ${left} quiet min if enough new was said`
      : `Notes once it’s quiet for ${left} more min`;
  }
  if (c.state === 'failed') return `Notes failed${c.error ? `: ${c.error}` : ''}`;
  return stateLabel(c) + (c.stale ? ' · words arrived after these notes' : '');
}

/** Conversations that aren't really conversations read quieter in the list. */
export const isQuiet = (c: ConversationRow) => c.state === 'short' || !!(c.notes && ['media', 'noise', 'dictation'].includes(c.notes.kind));

export const titleOf = (c: ConversationRow) => c.notes?.title || c.title || (c.state === 'open' ? 'In progress' : 'Untitled conversation');
