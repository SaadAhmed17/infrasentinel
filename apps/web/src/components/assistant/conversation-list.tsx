'use client';

import { MessageSquarePlus, Trash2 } from 'lucide-react';

export interface ConversationSummary {
  id: string;
  title: string;
  updatedAt: string;
}

interface Props {
  conversations: ConversationSummary[];
  currentId: string | null;
  disabled: boolean;
  onSelect: (id: string) => void;
  onNew: () => void;
  onDelete: (id: string) => void;
}

// The signed-in user's own conversations (GET /rag/conversations, newest first): a sidebar on wide
// screens, a drop-down on narrow ones.
export function ConversationList({ conversations, currentId, disabled, onSelect, onNew, onDelete }: Props) {
  const newButton = (
    <button
      type="button"
      onClick={onNew}
      disabled={disabled}
      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-600 shadow-sm hover:bg-slate-50 disabled:opacity-50"
    >
      <MessageSquarePlus className="size-4" aria-hidden />
      New conversation
    </button>
  );

  return (
    <>
      {/* narrow screens */}
      <div className="flex shrink-0 gap-2 border-b border-slate-200 bg-white px-4 py-2 lg:hidden">
        <select
          aria-label="Conversation"
          value={currentId ?? ''}
          disabled={disabled}
          onChange={(e) => (e.target.value ? onSelect(e.target.value) : onNew())}
          className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700"
        >
          <option value="">New conversation</option>
          {conversations.map((c) => (
            <option key={c.id} value={c.id}>
              {c.title}
            </option>
          ))}
        </select>
        {currentId && (
          <button
            type="button"
            onClick={() => onDelete(currentId)}
            disabled={disabled}
            aria-label="Delete this conversation"
            className="rounded-lg border border-slate-200 bg-white px-2 text-slate-500 hover:text-red-600 disabled:opacity-50"
          >
            <Trash2 className="size-4" aria-hidden />
          </button>
        )}
      </div>

      {/* wide screens */}
      <aside className="hidden w-60 shrink-0 flex-col gap-3 border-r border-slate-200 bg-white p-3 lg:flex">
        {newButton}
        <nav aria-label="Conversations" className="min-h-0 flex-1 space-y-1 overflow-y-auto">
          {conversations.length === 0 && (
            <p className="px-2 text-xs text-slate-400">Your questions are saved here as conversations.</p>
          )}
          {conversations.map((c) => {
            const active = c.id === currentId;
            return (
              <div
                key={c.id}
                className={`group flex items-center rounded-lg ${active ? 'bg-indigo-50' : 'hover:bg-slate-100'}`}
              >
                <button
                  type="button"
                  onClick={() => onSelect(c.id)}
                  disabled={disabled}
                  aria-current={active ? 'true' : undefined}
                  className={`min-w-0 flex-1 truncate px-3 py-2 text-left text-sm ${
                    active ? 'font-medium text-indigo-700' : 'text-slate-600'
                  }`}
                  title={c.title}
                >
                  {c.title}
                </button>
                <button
                  type="button"
                  onClick={() => onDelete(c.id)}
                  disabled={disabled}
                  aria-label={`Delete conversation: ${c.title}`}
                  className="px-2 text-slate-400 opacity-0 hover:text-red-600 focus:opacity-100 group-hover:opacity-100"
                >
                  <Trash2 className="size-3.5" aria-hidden />
                </button>
              </div>
            );
          })}
        </nav>
      </aside>
    </>
  );
}
