'use client';

import Link from 'next/link';
import { ChevronRight } from 'lucide-react';

// What the new pipeline (ASSISTANT_PIPELINE=v2 in the AI service) adds to an answer. The API passes
// these through unchanged (apps/api/src/rag/rag.service.ts, RagQueryResponse).
export interface Citation {
  id: string; // E1, E2, ...
  sourceType: string;
  sourceId: string | null;
  label: string;
  link: string | null;
}

export interface EvidenceItem {
  id: string;
  type: string;
  sourceId: string | null;
  label: string;
  calculated: boolean;
}

export type Groundedness = 'cited' | 'partly cited' | 'uncited' | null;

// What the router searched (pipeline.scope_of in the AI service).
export interface Scope {
  period?: string | null;
  servers?: string[];
}

// The model that wrote the answer; external: the evidence was sent outside the organization.
export interface AnswerModel {
  provider: string;
  model: string | null;
  external: boolean;
}

// "Searched: InfraServer01 · today", so a user can see what the answer covers.
export function ScopeLine({ scope }: { scope?: Scope }) {
  if (!scope) return null;
  const parts = [scope.servers?.length ? scope.servers.join(', ') : 'all servers'];
  if (scope.period) parts.push(scope.period);
  return <p className="mt-1.5 text-[11px] text-slate-400">Searched: {parts.join(' · ')}</p>;
}

export function ModelLine({ model }: { model?: AnswerModel }) {
  if (!model) return null;
  // Groq is the only model, so the answer always comes from an external service.
  return (
    <p className="mt-0.5 text-[11px] text-slate-400">
      Written by {model.model ?? model.provider} ({model.provider}, external service)
    </p>
  );
}

const CITATION = /\[(E\d+(?:\s*,\s*E\d+)*)\]/g;

// Only links inside this app: a path, never another site or a protocol-relative URL.
function safeLink(link: string | null): string | null {
  return link && link.startsWith('/') && !link.startsWith('//') ? link : null;
}

function Chip({ id, citation }: { id: string; citation?: Citation }) {
  const className =
    'mx-0.5 inline-flex items-center rounded-md border px-1.5 py-px align-baseline text-[11px] font-medium';
  const href = safeLink(citation?.link ?? null);
  if (citation && href) {
    return (
      <Link
        href={href}
        title={citation.label}
        className={`${className} border-indigo-200 bg-white text-indigo-700 hover:bg-indigo-50`}
      >
        {id}
      </Link>
    );
  }
  return (
    <span title={citation?.label ?? 'Evidence item'} className={`${className} border-slate-200 bg-white text-slate-500`}>
      {id}
    </span>
  );
}

// The answer text with each [E#] shown as a small chip that opens the record it cites. The AI
// service has already removed citations of evidence that was not sent.
export function CitedText({ text, citations }: { text: string; citations: Citation[] }) {
  const byId = new Map(citations.map((c) => [c.id, c]));
  const parts: React.ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(CITATION)) {
    const start = match.index ?? 0;
    if (start > last) parts.push(text.slice(last, start));
    for (const id of match[1].split(/\s*,\s*/)) {
      parts.push(<Chip key={`${start}-${id}`} id={id} citation={byId.get(id)} />);
    }
    last = start + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return <p className="whitespace-pre-wrap">{parts}</p>;
}

// The short label under an answer that is not from the evidence (lib/assistant.ts, answerStyle).
export function AnswerKindNote({ label }: { label?: string }) {
  if (!label) return null;
  return <p className="mt-1.5 text-[11px] font-medium text-slate-500">{label}</p>;
}

const GROUNDEDNESS_TEXT: Record<Exclude<Groundedness, null>, string> = {
  cited: 'Every fact cites its evidence',
  'partly cited': 'Some lines have no citation: check them against the evidence',
  uncited: 'No citations: check this answer against the evidence',
};

export function GroundednessNote({ groundedness }: { groundedness: Groundedness }) {
  if (!groundedness) return null;
  const tone = groundedness === 'cited' ? 'text-emerald-700' : 'text-amber-700';
  return <p className={`mt-1.5 text-[11px] ${tone}`}>{GROUNDEDNESS_TEXT[groundedness]}</p>;
}

const TYPE_TEXT: Record<string, string> = {
  INCIDENT: 'Incident',
  EVENT: 'Security event',
  SERVER: 'Server',
  RULE: 'Rule',
  RUNBOOK: 'Runbook',
  CALCULATED: 'Calculated',
};

export function EvidenceList({ evidence }: { evidence: EvidenceItem[] }) {
  if (evidence.length === 0) return null;
  return (
    <details className="group mt-2 w-full">
      <summary className="flex cursor-pointer list-none items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-700">
        <ChevronRight className="size-3.5 transition-transform group-open:rotate-90" aria-hidden />
        Evidence ({evidence.length} items sent to the model)
      </summary>
      <ul className="mt-2 space-y-1">
        {evidence.map((e) => (
          <li key={e.id} className="flex items-baseline gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs">
            <span className="font-medium text-slate-500">{e.id}</span>
            <span className="text-slate-400">{TYPE_TEXT[e.type] ?? e.type}</span>
            <span className="min-w-0 flex-1 text-slate-700">{e.label}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
