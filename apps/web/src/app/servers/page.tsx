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
import { INPUT, LABEL, TABLE, TD, TH, THEAD_ROW, TR } from '@/components/ui/styles';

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

const ROW_BUTTON =
  'inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors';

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
    <div className="p-6 lg:p-10">
      <div className="mx-auto max-w-6xl">
        <PageHeader
          eyebrow="Servers"
          title="Your monitored"
          accent="servers."
          description="Every server with a monitoring agent. Click a name to see its live metrics."
          actions={
            <button
              onClick={() => setShowCreateForm(!showCreateForm)}
              aria-expanded={showCreateForm}
              className="inline-flex items-center gap-1.5 rounded-full bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition-colors hover:bg-indigo-700"
            >
              <Plus className="size-4" aria-hidden />
              Add server
            </button>
          }
        />

        {newApiKey && (
          <div className="mb-6 rounded-2xl border border-indigo-200 bg-indigo-50/60 p-5">
            <p className="flex items-center gap-2.5 text-sm font-semibold text-slate-900">
              <span className="flex size-7 items-center justify-center rounded-full bg-slate-900 text-indigo-400">
                <KeyRound className="size-3.5" aria-hidden />
              </span>
              Copy this API key now. It won&apos;t be shown again.
            </p>
            <code className="mt-3 block rounded-xl border border-slate-200 bg-white px-3 py-2 font-mono text-xs break-all text-slate-700">
              {newApiKey}
            </code>
            <button
              onClick={() => setNewApiKey(null)}
              className="mt-3 text-xs font-medium text-indigo-600 hover:text-indigo-700"
            >
              I&apos;ve saved it, dismiss
            </button>
          </div>
        )}

        {showCreateForm && (
          <Card className="mb-6 p-6">
            <form onSubmit={handleCreate}>
              <h2 className="mb-4 text-lg font-semibold tracking-[-0.02em] text-slate-900">
                Add a <em className="accent-serif">server</em>
              </h2>
              <label htmlFor="new-server-name" className={LABEL}>
                Server name
              </label>
              <div className="mt-1 flex flex-wrap gap-2">
                <input
                  id="new-server-name"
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
                  className="rounded-full bg-slate-900 px-5 py-2 text-sm font-medium text-slate-50 shadow-sm transition-opacity hover:opacity-90 disabled:opacity-50"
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

        <div className="mb-4 inline-flex flex-wrap gap-1 rounded-full border border-slate-200 bg-white p-1">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              onClick={() => setFilter(f.key)}
              aria-pressed={filter === f.key}
              className={`rounded-full px-3.5 py-1 text-sm font-medium transition-colors ${
                filter === f.key ? 'bg-slate-900 text-slate-50' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
              }`}
            >
              {f.label}
              <span className="ml-1.5 font-mono text-xs text-slate-400 tabular-nums">
                {servers.filter((s) => matchesFilter(s, f.key)).length}
              </span>
            </button>
          ))}
        </div>

        {error && <p className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700">{error}</p>}

        <Card className="overflow-hidden">
          {!loaded ? (
            <SkeletonRows rows={4} />
          ) : servers.length === 0 ? (
            <EmptyState
              icon={ServerIcon}
              title="No servers yet"
              hint="Click Add server, then run the agent on that machine with the API key it gives you."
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
              <table className={TABLE}>
                <thead>
                  <tr className={THEAD_ROW}>
                    <th className={TH}>Name</th>
                    <th className={TH}>Status</th>
                    <th className={TH}>Last heartbeat</th>
                    <th className={`${TH} text-right`}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((s) => (
                    <tr key={s.id} className={TR}>
                      <td className={TD}>
                        {editingServerId === s.id ? (
                          <div className="flex items-center gap-2">
                            <input
                              value={editName}
                              onChange={(e) => setEditName(e.target.value)}
                              aria-label={`New name for ${s.name}`}
                              className={`py-1 ${INPUT}`}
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
                            <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-slate-900 text-indigo-400 transition-colors group-hover:bg-indigo-600 group-hover:text-white">
                              <ServerIcon className="size-4" aria-hidden />
                            </span>
                            {/* one line each; on phones long names end in "..." so the status column stays in view */}
                            <span className="max-w-40 min-w-0 whitespace-nowrap sm:max-w-none" title={s.hostname ? `${s.name} (${s.hostname})` : s.name}>
                              <span className="block truncate font-medium tracking-[-0.01em] text-slate-900 group-hover:text-indigo-600">{s.name}</span>
                              {s.hostname && <span className="block truncate font-mono text-xs text-slate-500">{s.hostname}</span>}
                            </span>
                          </Link>
                        )}
                      </td>
                      <td className={TD}>
                        <ServerStatusBadge status={s.status} />
                      </td>
                      <td className={`${TD} font-mono text-xs whitespace-nowrap text-slate-500`} title={s.lastHeartbeat ? dateTime(s.lastHeartbeat) : undefined}>
                        {timeAgo(s.lastHeartbeat)}
                      </td>
                      <td className={TD}>
                        <div className="flex items-center justify-end gap-2">
                          <button
                            onClick={() => { setEditingServerId(s.id); setEditName(s.name); }}
                            className={`${ROW_BUTTON} border-slate-200 text-slate-700 hover:border-slate-300 hover:bg-slate-100`}
                          >
                            <Pencil className="size-3" aria-hidden />
                            Rename
                          </button>
                          <button
                            onClick={() => handleRegenerateKey(s.id, s.name)}
                            className={`${ROW_BUTTON} border-slate-200 text-slate-700 hover:border-indigo-300 hover:text-indigo-700`}
                          >
                            <KeyRound className="size-3" aria-hidden />
                            Regenerate key
                          </button>
                          <button
                            onClick={() => handleDeleteServer(s.id, s.name)}
                            className={`${ROW_BUTTON} border-red-200 text-red-700 hover:bg-red-50`}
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
