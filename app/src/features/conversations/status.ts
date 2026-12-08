import type { BadgeTone, IconName } from '../../ui';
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

export const titleOf = (c: ConversationRow) => c.notes?.title || c.title
  || (isDictation(c) ? `Dictation to ${c.dictated_to.join(', ')}` : c.state === 'open' ? 'In progress' : 'Untitled conversation');

type Medium = { name: string; icon: IconName; spoken: boolean };
const MEDIA: Record<string, Medium> = {
  imessage: { name: 'Text', icon: 'message-circle', spoken: false },
  slack: { name: 'Slack', icon: 'hash', spoken: false },
  gmail: { name: 'Email', icon: 'mail', spoken: false },
  mac_typed: { name: 'Typed', icon: 'type', spoken: false },
  call_transcript: { name: 'Call', icon: 'phone', spoken: true },
  room: { name: 'In person', icon: 'mic', spoken: true },
  phone_room: { name: 'In person · iPhone', icon: 'smartphone', spoken: true },
};
const DICTATION: Medium = { name: 'Dictation', icon: 'edit-3', spoken: true };

type Who = Pick<ConversationRow, 'stream' | 'label' | 'words' | 'dictated_words' | 'dictated_to'>;

/** Mostly words spoken into an AI app (e.g. Claude Code via Vowen), not to a person. */
export const isDictation = (c: Who) => c.dictated_words > 0 && c.dictated_words * 2 >= c.words;

/** How a conversation happened: texts, a call, talk in the room, or dictation to an AI app. */
export const mediumOf = (c: Who): Medium => (isDictation(c) ? DICTATION : MEDIA[c.stream.split(':')[0]] ?? { name: 'Spoken', icon: 'mic', spoken: true });

/** Who it was with, as a phrase: "with Robert Smith", "to Claude Code", or null when nobody is known. */
export function withWhom(c: Who, people?: string[]) {
  if (isDictation(c)) return `to ${c.dictated_to.join(', ')}`;
  const s = c.stream.split(':')[0];
  if (s === 'room' || s === 'phone_room') return people?.length ? `with ${people.join(', ')}` : null;
  return `with ${c.label}`;
}
