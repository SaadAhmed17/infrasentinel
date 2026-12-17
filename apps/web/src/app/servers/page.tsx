'use client';

import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { KeyRound, Pencil, Plus, Server as ServerIcon, ServerOff, Trash2 } from 'lucide-react';
import { ProtectedRoute } from '@/components/protected-route';
import { apiClient } from '@/lib/api-client';
import { dateTime, timeAgo } from '@/lib/format';
import { ServerStatusBadge } from '@/components/ui/badges';
import { Card, EmptyState, PageHeader, SkeletonRows } from '@/components/ui/states';

interface Server {
  id: string;
  name: string;
  hostname: string | null;
  status: 'ONLINE' | 'OFFLINE' | 'UNKNOWN';
  lastHeartbeat: string | null;
  createdAt: string;
}

// "Offline" means every server that is not ONLINE (OFFLINE or never connected), the same
// count as the dashboard's "Servers Offline" card, which links here with ?status=OFFLINE.
type Filter = 'ALL' | 'ONLINE' | 'OFFLINE';
const FILTERS: { key: Filter; label: string }[] = [
  { key: 'ALL', label: 'All' },
  { key: 'ONLINE', label: 'Online' },
  { key: 'OFFLINE', label: 'Offline' },
];

function matchesFilter(s: Server, filter: Filter) {
  if (filter === 'ONLINE') return s.status === 'ONLINE';
  if (filter === 'OFFLINE') return s.status !== 'ONLINE';
  return true;
}

const INPUT =
  'rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20';
const ROW_BUTTON =
  'inline-flex items-center gap-1 rounded-md border px-2 py-1 text-xs font-medium transition-colors';

function ServersContent() {
  const params = useSearchParams();
  const statusParam = params.get('status');
  const [filter, setFilter] = useState<Filter>(
    statusParam === 'ONLINE' || statusParam === 'OFFLINE' ? statusParam : 'ALL',
  );
  const [servers, setServers] = useState<Server[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  const [showCreateForm, setShowCreateForm] = useState(false);
  const [newServerName, setNewServerName] = useState('');
  const [creating, setCreating] = useState(false);
  const [newApiKey, setNewApiKey] = useState<string | null>(null);
  const [editingServerId, setEditingServerId] = useState<string | null>(null);
  const [editName, setEditName] = useState('');

  function loadServers() {
    apiClient
      .get<Server[]>('/servers')
      .then(setServers)
      .catch((err) => setError(err.message))
      .finally(() => setLoaded(true));
  }

  useEffect(() => {
    loadServers();
    const interval = setInterval(loadServers, 10000);
    return () => clearInterval(interval);
  }, []);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setCreating(true);
    setError('');
    try {
      const result = await apiClient.post<{ apiKey: string }>('/servers', { name: newServerName });
      setNewApiKey(result.apiKey);
      setNewServerName('');
      loadServers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create server');
    } finally {
      setCreating(false);
    }
  }

  async function handleRename(id: string) {
    await apiClient.patch(`/servers/${id}`, { name: editName });
    setEditingServerId(null);
    loadServers();
  }

  async function handleDeleteServer(id: string, name: string) {
    if (confirm(`Delete server "${name}"? This permanently removes its metrics and alert history.`)) {
      await apiClient.delete(`/servers/${id}`);
      loadServers();
    }
  }

  async function handleRegenerateKey(id: string, name: string) {
    if (confirm(`Regenerate API key for "${name}"? The old key will stop working immediately.`)) {
      const result = await apiClient.post<{ apiKey: string }>(`/servers/${id}/regenerate-key`, {});
      setNewApiKey(result.apiKey);
    }
  }

  const visible = servers.filter((s) => matchesFilter(s, filter));

  return (
    <div className="p-6 lg:p-8">
      <div className="mx-auto max-w-5xl">
        <PageHeader
          title="Servers"
          description="Every server with a monitoring agent. Click a name to see its live metrics."
          actions={
            <button
              onClick={() => setShowCreateForm(!showCreateForm)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700"
            >
              <Plus className="size-4" aria-hidden />
              Add Server
            </button>
          }
        />

        {newApiKey && (
          <div className="mb-6 rounded-xl border border-amber-200 bg-amber-50 p-4">
            <p className="flex items-center gap-2 text-sm font-medium text-amber-900">
              <KeyRound className="size-4" aria-hidden />
              Copy this API key now. It won&apos;t be shown again.
            </p>
            <code className="mt-2 block break-all rounded-lg bg-white p-2 font-mono text-xs text-slate-700">{newApiKey}</code>
            <button
              onClick={() => setNewApiKey(null)}
              className="mt-2 text-xs font-medium text-amber-800 underline"
            >
              I&apos;ve saved it, dismiss
            </button>
          </div>
        )}

        {showCreateForm && (
          <Card className="mb-6 p-5">
            <form onSubmit={handleCreate}>
              <label className="block text-sm font-medium text-slate-700">Server name</label>
              <div className="mt-1.5 flex flex-wrap gap-2">
                <input
                  type="text"
                  required
                  value={newServerName}
                  onChange={(e) => setNewServerName(e.target.value)}
                  placeholder="e.g. Production DB Server"
                  className={`min-w-56 flex-1 ${INPUT}`}
                />
                <button
                  type="submit"
                  disabled={creating}
                  className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
                >
                  {creating ? 'Creating...' : 'Create'}
                </button>
              </div>
              <p className="mt-2 text-xs text-slate-500">
                You will get an API key for the agent on that server.
              </p>
            </form>
          </Card>
        )}

        <div className="mb-4 flex flex-wrap gap-2">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              onClick={() => setFilter(f.key)}
              className={`rounded-full px-3 py-1 text-sm font-medium ring-1 ring-inset transition-colors ${
                filter === f.key
                  ? 'bg-indigo-600 text-white ring-indigo-600'
                  : 'bg-white text-slate-600 ring-slate-200 hover:bg-slate-50'
              }`}
            >
              {f.label}
              <span className={`ml-1.5 text-xs ${filter === f.key ? 'text-indigo-100' : 'text-slate-400'}`}>
                {servers.filter((s) => matchesFilter(s, f.key)).length}
              </span>
            </button>
          ))}
        </div>

        {error && <p className="mb-4 rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">{error}</p>}

        <Card className="overflow-hidden">
          {!loaded ? (
            <SkeletonRows rows={4} />
          ) : servers.length === 0 ? (
            <EmptyState
              icon={ServerIcon}
              title="No servers yet"
              hint="Click Add Server, then run the agent on that machine with the API key it gives you."
            />
          ) : visible.length === 0 ? (
            <EmptyState
              icon={filter === 'OFFLINE' ? ServerIcon : ServerOff}
              tone={filter === 'OFFLINE' ? 'emerald' : 'slate'}
              title={`No ${filter.toLowerCase()} servers`}
              hint={filter === 'OFFLINE' ? 'Every server is reporting.' : undefined}
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-slate-100 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
                    <th className="px-5 py-3">Name</th>
                    <th className="px-5 py-3">Status</th>
                    <th className="px-5 py-3">Last heartbeat</th>
                    <th className="px-5 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {visible.map((s) => (
                    <tr key={s.id} className="hover:bg-slate-50">
                      <td className="px-5 py-3">
                        {editingServerId === s.id ? (
                          <div className="flex items-center gap-2">
                            <input
                              value={editName}
                              onChange={(e) => setEditName(e.target.value)}
                              className="rounded-md border border-slate-300 px-2 py-1 text-sm focus:border-indigo-500 focus:outline-none"
                            />
                            <button onClick={() => handleRename(s.id)} className="text-xs font-medium text-indigo-600 hover:underline">
                              Save
                            </button>
                            <button onClick={() => setEditingServerId(null)} className="text-xs text-slate-500 hover:underline">
                              Cancel
                            </button>
                          </div>
                        ) : (
                          <Link href={`/servers/${s.id}`} className="group flex items-center gap-3">
                            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-500 group-hover:bg-indigo-50 group-hover:text-indigo-600">
                              <ServerIcon className="size-4" aria-hidden />
                            </span>
                            <span>
                              <span className="block font-medium text-slate-900 group-hover:text-indigo-600">{s.name}</span>
                              {s.hostname && <span className="block text-xs text-slate-500">{s.hostname}</span>}
                            </span>
                          </Link>
                        )}
                      </td>
                      <td className="px-5 py-3">
                        <ServerStatusBadge status={s.status} />
                      </td>
                      <td className="px-5 py-3 text-slate-600" title={s.lastHeartbeat ? dateTime(s.lastHeartbeat) : undefined}>
                        {timeAgo(s.lastHeartbeat)}
                      </td>
                      <td className="px-5 py-3">
                        <div className="flex items-center justify-end gap-2">
                          <button
                            onClick={() => { setEditingServerId(s.id); setEditName(s.name); }}
                            className={`${ROW_BUTTON} border-slate-200 text-slate-700 hover:bg-slate-100`}
                          >
                            <Pencil className="size-3" aria-hidden />
                            Rename
                          </button>
                          <button
                            onClick={() => handleRegenerateKey(s.id, s.name)}
                            className={`${ROW_BUTTON} border-amber-200 text-amber-700 hover:bg-amber-50`}
                          >
                            <KeyRound className="size-3" aria-hidden />
                            Regenerate key
                          </button>
                          <button
                            onClick={() => handleDeleteServer(s.id, s.name)}
                            className={`${ROW_BUTTON} border-red-200 text-red-600 hover:bg-red-50`}
                          >
                            <Trash2 className="size-3" aria-hidden />
                            Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

export default function ServersPage() {
  return (
    <ProtectedRoute>
      {/* useSearchParams needs a Suspense boundary in a statically built page */}
      <Suspense>
        <ServersContent />
      </Suspense>
    </ProtectedRoute>
  );
}
