// Small helpers for the assistant page (R6), kept free of React so Node's test runner can check
// them (assistant.test.mjs).

// The browser's IANA timezone (such as Asia/Karachi), sent with each question so that "today"
// means the asker's day. Undefined when the browser gives none; the AI service then uses its own
// default. The API checks the name again.
export function browserTimeZone(
  resolve: () => string | undefined = () => Intl.DateTimeFormat().resolvedOptions().timeZone,
): string | undefined {
  try {
    const zone = resolve();
    return zone && zone.length <= 64 ? zone : undefined;
  } catch {
    return undefined;
  }
}

// Answers the AI service marks as not coming from the evidence (answerKind, assistant/pipeline.py):
// each gets its own bubble and a short label, so a user can tell "nothing happened" from "this is
// not recorded", "this can't be seen here", a refused change or a question about which server.
export type AnswerKind = 'declined' | 'not_recorded' | 'clarify' | 'not_visible' | 'insufficient';

export interface AnswerStyle {
  label: string;
  bubble: string; // classes for the answer bubble
}

const ANSWER_STYLES: Record<AnswerKind, AnswerStyle> = {
  insufficient: {
    label: 'Nothing found in the records searched',
    bubble: 'border border-dashed border-slate-300 bg-white text-slate-600',
  },
  not_recorded: {
    label: 'Not recorded by InfraSentinel',
    bubble: 'border border-dashed border-amber-300 bg-amber-50/60 text-slate-700',
  },
  not_visible: {
    label: "Some of this data can't be seen here",
    bubble: 'border border-amber-300 bg-amber-50 text-slate-800',
  },
  declined: {
    label: "Read-only: the assistant can't make changes",
    bubble: 'border border-slate-300 bg-slate-50 text-slate-700',
  },
  clarify: {
    label: 'Needs a clearer question',
    bubble: 'border border-dashed border-indigo-300 bg-indigo-50/60 text-slate-700',
  },
};

// The style of an answer, or null for an ordinary answer from the evidence. Older answers carry
// only insufficientEvidence, and saved answers carry neither (they are not stored).
export function answerStyle(kind?: string | null, insufficientEvidence?: boolean): AnswerStyle | null {
  if (kind && Object.hasOwn(ANSWER_STYLES, kind)) return ANSWER_STYLES[kind as AnswerKind];
  return insufficientEvidence ? ANSWER_STYLES.insufficient : null;
}

// The example questions show until the first question of a conversation. Other messages, such as
// the "Reindexed ..." note, do not hide them.
export function showSuggestions(messages: { role: string }[]): boolean {
  return !messages.some((m) => m.role === 'user');
}
