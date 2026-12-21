'use client';

import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Bot, ChevronRight, MessageSquareText, RefreshCw, SendHorizontal, User } from 'lucide-react';
import { ProtectedRoute } from '@/components/protected-route';
import { useAuth } from '@/contexts/auth-context';
import { apiClient } from '@/lib/api-client';
import { SeverityBadge, StatusBadge } from '@/components/ui/badges';
import { PageHeader } from '@/components/ui/states';
import {
  AnswerKindNote,
  CitedText,
  EvidenceList,
  GroundednessNote,
  ModelLine,
  ScopeLine,
  type AnswerModel,
  type Citation,
  type Scope,
  type EvidenceItem,
  type Groundedness,
} from '@/components/assistant/cited-answer';
import { ConversationList, type ConversationSummary } from '@/components/assistant/conversation-list';
import { answerStyle, browserTimeZone } from '@/lib/assistant';

interface Source {
  incidentId: string;
  title: string;
  severity: string;
  status: string;
  relevance: number | null; // null: included because it is recent or unresolved, not found by similarity
}

interface RagResponse {
  answer: string;
  sources: Source[];
  // Set only when the answer was written without the language model (it failed, timed out or
  // returned nothing): the incidents found are listed instead.
  notice?: string;
  // Only from the new pipeline (ASSISTANT_PIPELINE=v2): the evidence sent, the answer's checked
  // [E#] citations, and whether every fact cites evidence.
  evidence?: EvidenceItem[];
  citations?: Citation[];
  groundedness?: Groundedness;
  scope?: Scope;
  insufficientEvidence?: boolean;
  model?: AnswerModel;
  // Only from the new pipeline: set when the answer is not from the evidence (declined, not
  // recorded, needs clarifying, can't be seen, nothing found); lib/assistant.ts gives its style.
  answerKind?: string;
  // The conversation this question was saved in (R5); absent if saving failed.
  conversationId?: string;
}

// A saved conversation as GET /rag/conversations/:id returns it.
interface SavedConversation {
  id: string;
  messages: { role: 'user' | 'assistant'; content: string; scope: Scope | null; citations: Citation[] | null }[];
}

interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  sources?: Source[];
  notice?: string;
  evidence?: EvidenceItem[];
  citations?: Citation[];
  groundedness?: Groundedness;
  scope?: Scope;
  insufficientEvidence?: boolean;
  model?: AnswerModel;
  answerKind?: string;
}

// The API refuses longer questions (rag.controller.ts, MAX_QUESTION_LENGTH).
const MAX_QUESTION_LENGTH = 500;

// Example questions, each checked against the database (docs/PROGRESS.md, 2026-12-11).
const EXAMPLE_QUESTIONS = [
  'Which incidents are still open right now?',
  'What happened on InfraServer01 in the last hour?',
  'Which servers are not sending heartbeats right now?',
  'Summarize the LSTM anomaly detections from today.',
  'Have there been any SSH brute-force attacks?',
];

// The style of an answer that is not from the evidence (lib/assistant.ts); null otherwise.
const kindOf = (m: ChatMessage) => (m.role === 'assistant' ? answerStyle(m.answerKind, m.insufficientEvidence) : null);

function Avatar({ role }: { role: ChatMessage['role'] }) {
  return role === 'assistant' ? (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-indigo-500 to-cyan-400 text-white shadow-sm">
      <Bot className="size-4" aria-hidden />
    </span>
  ) : (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-slate-200 text-slate-600">
      <User className="size-4" aria-hidden />
    </span>
  );
}

function AssistantContent() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [reindexing, setReindexing] = useState(false);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const { user } = useAuth();
  // Reindexing is for owners and admins only (the API answers 403 to other roles).
  const canReindex = user?.role === 'OWNER' || user?.role === 'ADMIN';

  // The list is a convenience: questions still work if it fails to load.
  function loadConversations() {
    apiClient
      .get<ConversationSummary[]>('/rag/conversations')
      .then(setConversations)
      .catch(() => undefined);
  }

  useEffect(() => {
    loadConversations();
  }, []);

  async function openConversation(id: string) {
    setError('');
    try {
      const saved = await apiClient.get<SavedConversation>(`/rag/conversations/${id}`);
      setConversationId(saved.id);
      setMessages(
        saved.messages.map((m) =>
          m.role === 'user'
            ? { role: 'user', content: m.content }
            : { role: 'assistant', content: m.content, citations: m.citations ?? undefined, scope: m.scope ?? undefined },
        ),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to open the conversation');
    }
  }

  function newConversation() {
    setConversationId(null);
    setMessages([]);
    setError('');
  }

  async function deleteConversation(id: string) {
    if (!window.confirm('Delete this conversation? This cannot be undone.')) return;
    setError('');
    try {
      await apiClient.delete<{ deleted: boolean }>(`/rag/conversations/${id}`);
      if (id === conversationId) newConversation();
      loadConversations();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete the conversation');
    }
  }

  // Keep the newest message in view.
  useEffect(() => {
    const list = listRef.current;
    if (list) list.scrollTo({ top: list.scrollHeight, behavior: 'smooth' });
  }, [messages, loading]);

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    await ask(input);
  }

  async function ask(question: string) {
    if (!question.trim() || loading) return;

    setMessages((prev) => [...prev, { role: 'user', content: question }]);
    setInput('');
    setLoading(true);
    setError('');

    try {
      const timezone = browserTimeZone(); // so "today" means the asker's day
      const result = await apiClient.post<RagResponse>('/rag/query', {
        question,
        ...(conversationId && { conversationId }),
        ...(timezone && { timezone }),
      });
      setMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: result.answer,
          sources: result.sources,
          notice: result.notice,
          evidence: result.evidence,
          citations: result.citations,
          groundedness: result.groundedness,
          scope: result.scope,
          insufficientEvidence: result.insufficientEvidence,
          model: result.model,
          answerKind: result.answerKind,
        },
      ]);
      if (result.conversationId) {
        setConversationId(result.conversationId);
        loadConversations();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to get an answer');
    } finally {
      setLoading(false);
    }
  }

  async function handleReindex() {
    setReindexing(true);
    setError('');
    try {
      const result = await apiClient.post<{ indexed: number }>('/rag/reindex', {});
      setMessages((prev) => [...prev, { role: 'assistant', content: `Reindexed ${result.indexed} incident(s). You can now ask questions about them.` }]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to reindex');
    } finally {
      setReindexing(false);
    }
  }

  return (
    // fills the content area below the top bar; the message list scrolls inside it
    <div className="flex h-full flex-col p-6 lg:p-8">
      <div className="mx-auto flex min-h-0 w-full max-w-5xl flex-1 flex-col lg:flex-row lg:gap-6">
        <ConversationList
          conversations={conversations}
          currentId={conversationId}
          disabled={loading}
          onSelect={(id) => void openConversation(id)}
          onNew={newConversation}
          onDelete={(id) => void deleteConversation(id)}
        />
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          <PageHeader
            title="AI Incident Assistant"
            description="Answers from your organization's own monitoring records. It only reads data and can't change anything."
            actions={
              canReindex ? (
                <button
                  onClick={handleReindex}
                  disabled={reindexing}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-600 shadow-sm hover:bg-slate-50 disabled:opacity-50"
                >
                  <RefreshCw className={`size-4 ${reindexing ? 'animate-spin' : ''}`} aria-hidden />
                  {reindexing ? 'Reindexing...' : 'Reindex incidents'}
                </button>
              ) : undefined
            }
          />

          <div
            ref={listRef}
            className="min-h-0 flex-1 space-y-5 overflow-y-auto rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
          >
            {messages.length === 0 && (
              <div className="flex h-full flex-col items-center justify-center text-center">
                <span className="mb-3 flex size-12 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
                  <MessageSquareText className="size-6" aria-hidden />
                </span>
                <p className="text-sm font-medium text-slate-700">Ask about your incidents</p>
                <p className="mt-1 max-w-sm text-sm text-slate-500">
                  Type a question below, or pick one of the example questions.
                </p>
              </div>
            )}
            {messages.map((m, i) => (
              <div key={i} className={`flex gap-3 ${m.role === 'user' ? 'flex-row-reverse' : ''}`}>
                <Avatar role={m.role} />
                <div className={`flex max-w-[85%] flex-col ${m.role === 'user' ? 'items-end' : 'items-start'}`}>
                  <div
                    className={`rounded-2xl px-4 py-2.5 text-sm leading-relaxed ${
                      m.role === 'user'
                        ? 'rounded-tr-sm bg-indigo-600 text-white'
                        : kindOf(m)
                          ? `rounded-tl-sm ${kindOf(m)?.bubble}`
                          : 'rounded-tl-sm bg-slate-100 text-slate-800'
                    }`}
                  >
                    {m.citations ? (
                      <CitedText text={m.content} citations={m.citations} />
                    ) : (
                      <p className="whitespace-pre-wrap">{m.content}</p>
                    )}
                  </div>
                  <AnswerKindNote label={kindOf(m)?.label} />
                  {m.groundedness !== undefined && <GroundednessNote groundedness={m.groundedness} />}
                  {m.role === 'assistant' && <ScopeLine scope={m.scope} />}
                  {m.role === 'assistant' && <ModelLine model={m.model} />}
                  {m.notice && (
                    <p
                      role="status"
                      className="mt-2 flex items-start gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800"
                    >
                      <AlertTriangle className="mt-px size-3.5 shrink-0" aria-hidden />
                      {m.notice}
                    </p>
                  )}
                  {m.sources && m.sources.length > 0 && (
                    <details className="group mt-2 w-full">
                      <summary className="flex cursor-pointer list-none items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-700">
                        <ChevronRight className="size-3.5 transition-transform group-open:rotate-90" aria-hidden />
                        Sources ({m.sources.length} incidents read)
                      </summary>
                      <ul className="mt-2 space-y-1.5">
                        {m.sources.map((s) => (
                          <li
                            key={s.incidentId}
                            className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600"
                          >
                            <SeverityBadge severity={s.severity} />
                            <StatusBadge status={s.status} />
                            <span className="min-w-0 flex-1 text-slate-800">{s.title}</span>
                            <span className="text-slate-400">
                              {s.relevance === null ? 'recent or open' : `${(s.relevance * 100).toFixed(0)}% relevant`}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                  {m.evidence && <EvidenceList evidence={m.evidence} />}
                </div>
              </div>
            ))}
            {loading && (
              <div className="flex gap-3">
                <Avatar role="assistant" />
                <div className="flex items-center gap-1 rounded-2xl rounded-tl-sm bg-slate-100 px-4 py-3" aria-label="Thinking">
                  <span className="size-1.5 animate-bounce rounded-full bg-slate-400 [animation-delay:-0.3s]" />
                  <span className="size-1.5 animate-bounce rounded-full bg-slate-400 [animation-delay:-0.15s]" />
                  <span className="size-1.5 animate-bounce rounded-full bg-slate-400" />
                </div>
              </div>
            )}
          </div>

          {error && <p className="mt-3 rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">{error}</p>}

          <div className="mt-4 flex flex-wrap gap-2">
            {EXAMPLE_QUESTIONS.map((q) => (
              <button
                key={q}
                type="button"
                onClick={() => ask(q)}
                disabled={loading}
                className="rounded-full border border-indigo-200 bg-white px-3 py-1 text-xs text-indigo-700 transition-colors hover:bg-indigo-50 disabled:opacity-50"
              >
                {q}
              </button>
            ))}
          </div>

          <form onSubmit={handleSend} className="mt-3 flex gap-2 rounded-xl border border-slate-200 bg-white p-1.5 shadow-sm focus-within:border-indigo-400 focus-within:ring-2 focus-within:ring-indigo-500/20">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              maxLength={MAX_QUESTION_LENGTH}
              placeholder="Ask about your incidents, or a follow-up such as “why?”"
              className="flex-1 bg-transparent px-3 py-2 text-sm focus:outline-none"
            />
            <button
              type="submit"
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              <SendHorizontal className="size-4" aria-hidden />
              Send
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}

export default function AssistantPage() {
  return (
    <ProtectedRoute>
      <AssistantContent />
    </ProtectedRoute>
  );
}
