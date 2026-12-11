'use client';

import { useState } from 'react';
import { ProtectedRoute } from '@/components/protected-route';
import { apiClient } from '@/lib/api-client';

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
}

interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  sources?: Source[];
}

function severityColor(s: string) {
  switch (s) {
    case 'CRITICAL': return 'bg-red-100 text-red-700';
    case 'HIGH': return 'bg-orange-100 text-orange-700';
    case 'MEDIUM': return 'bg-yellow-100 text-yellow-700';
    default: return 'bg-gray-100 text-gray-600';
  }
}

// Example questions, each checked against the database (docs/PROGRESS.md, 2026-12-11).
const EXAMPLE_QUESTIONS = [
  'Which incidents are still open right now?',
  'What happened on InfraServer01 in the last hour?',
  'Which servers are not sending heartbeats right now?',
  'Summarize the LSTM anomaly detections from today.',
  'Have there been any SSH brute-force attacks?',
];

function AssistantContent() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [reindexing, setReindexing] = useState(false);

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
      const result = await apiClient.post<RagResponse>('/rag/query', { question });
      setMessages((prev) => [...prev, { role: 'assistant', content: result.answer, sources: result.sources }]);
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
    // fills the screen below the 3.5rem top bar; the message list scrolls inside it
    <div className="flex h-[calc(100dvh-3.5rem)] flex-col p-6 lg:p-8">
      <div className="mx-auto flex min-h-0 w-full max-w-2xl flex-1 flex-col">
        <div className="mb-6 flex items-center justify-between">
          <h1 className="text-xl font-semibold">AI Incident Assistant</h1>
          <button
            onClick={handleReindex}
            disabled={reindexing}
            className="rounded-md border px-3 py-1.5 text-sm text-gray-600 hover:bg-gray-50 disabled:opacity-50"
          >
            {reindexing ? 'Reindexing...' : 'Reindex incidents'}
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto rounded-lg border bg-white p-4 shadow-sm">
          {messages.length === 0 && (
            <p className="text-center text-sm text-gray-400">
              Ask about your incidents, or pick one of the example questions below.
            </p>
          )}
          {messages.map((m, i) => (
            <div key={i} className={m.role === 'user' ? 'text-right' : ''}>
              <div className={`inline-block max-w-[85%] rounded-lg px-3 py-2 text-sm text-left ${
                m.role === 'user' ? 'bg-blue-600 text-white' : 'bg-gray-100 text-gray-800'
              }`}>
                <p className="whitespace-pre-wrap">{m.content}</p>
              </div>
              {m.sources && m.sources.length > 0 && (
                <details className="mt-2">
                  <summary className="cursor-pointer text-xs font-medium text-gray-500">
                    Sources ({m.sources.length} incidents read)
                  </summary>
                  <div className="mt-1 space-y-1">
                    {m.sources.map((s) => (
                      <div key={s.incidentId} className="flex items-center gap-2 text-xs text-gray-600">
                        <span className={`rounded-full px-2 py-0.5 font-medium ${severityColor(s.severity)}`}>{s.severity}</span>
                        <span>{s.title}</span>
                        <span className="text-gray-500">{s.status}</span>
                        <span className="text-gray-400">
                          {s.relevance === null ? '(recent or open)' : `(${(s.relevance * 100).toFixed(0)}% relevant)`}
                        </span>
                      </div>
                    ))}
                  </div>
                </details>
              )}
            </div>
          ))}
          {loading && <p className="text-sm text-gray-400">Thinking...</p>}
        </div>

        {error && <p className="mt-2 text-sm text-red-600">{error}</p>}

        <div className="mt-4 flex flex-wrap gap-2">
          {EXAMPLE_QUESTIONS.map((q) => (
            <button
              key={q}
              type="button"
              onClick={() => ask(q)}
              disabled={loading}
              className="rounded-full border border-blue-200 bg-white px-3 py-1 text-xs text-blue-700 hover:bg-blue-50 disabled:opacity-50"
            >
              {q}
            </button>
          ))}
        </div>

        <form onSubmit={handleSend} className="mt-4 flex gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about your incidents..."
            className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={loading}
            className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            Send
          </button>
        </form>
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