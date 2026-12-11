'use client';

import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { ProtectedRoute } from '@/components/protected-route';
import { apiClient } from '@/lib/api-client';

interface Server {
  id: string;
  name: string;
  hostname: string | null;
  status: 'ONLINE' | 'OFFLINE' | 'UNKNOWN';
  lastHeartbeat: string | null;
  createdAt: string;
}

function statusColor(status: Server['status']) {
  switch (status) {
    case 'ONLINE':
      return 'bg-green-100 text-green-700';
    case 'OFFLINE':
      return 'bg-red-100 text-red-700';
    default:
      return 'bg-gray-100 text-gray-600';
  }
}

function timeSince(dateStr: string | null) {
  if (!dateStr) return 'Never';
  const seconds = Math.floor((Date.now() - new Date(dateStr).getTime()) / 1000);
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  return `${Math.floor(seconds / 3600)}h ago`;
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

function ServersContent() {
  const params = useSearchParams();
  const statusParam = params.get('status');
  const [filter, setFilter] = useState<Filter>(
    statusParam === 'ONLINE' || statusParam === 'OFFLINE' ? statusParam : 'ALL',
  );
  const [servers, setServers] = useState<Server[]>([]);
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
      .catch((err) => setError(err.message));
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

  return (
    <div className="p-6 lg:p-8">
      <div className="mx-auto max-w-3xl">
        <div className="mb-6 flex items-center justify-between">
          <h1 className="text-xl font-semibold">Servers</h1>
          <button
            onClick={() => setShowCreateForm(!showCreateForm)}
            className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
          >
            + Add Server
          </button>
        </div>

        {newApiKey && (
          <div className="mb-6 rounded-lg border border-yellow-300 bg-yellow-50 p-4">
            <p className="text-sm font-medium text-yellow-800">
              Server created. Copy this API key now — it won&apos;t be shown again.
            </p>
            <code className="mt-2 block break-all rounded bg-white p-2 text-xs">{newApiKey}</code>
            <button
              onClick={() => setNewApiKey(null)}
              className="mt-2 text-xs text-yellow-700 underline"
            >
              I&apos;ve saved it, dismiss
            </button>
          </div>
        )}

        {showCreateForm && (
          <form onSubmit={handleCreate} className="mb-6 rounded-lg border bg-white p-4 shadow-sm">
            <label className="block text-sm font-medium text-gray-700">Server name</label>
            <div className="mt-1 flex gap-2">
              <input
                type="text"
                required
                value={newServerName}
                onChange={(e) => setNewServerName(e.target.value)}
                placeholder="e.g. Production DB Server"
                className="flex-1 rounded-md border border-gray-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
              />
              <button
                type="submit"
                disabled={creating}
                className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {creating ? 'Creating...' : 'Create'}
              </button>
            </div>
          </form>
        )}

        <div className="mb-4 flex gap-2">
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

        <div className="rounded-lg border bg-white p-6 shadow-sm">
          {error && <p className="mb-4 text-sm text-red-600">{error}</p>}
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-gray-500">
                <th className="pb-2">Name</th>
                <th className="pb-2">Status</th>
                <th className="pb-2">Last Heartbeat</th>
                <th className="pb-2"></th>
              </tr>
            </thead>
            <tbody>
              {servers.filter((s) => matchesFilter(s, filter)).map((s) => (
                <tr key={s.id} className="border-b last:border-0">
                  <td className="py-2">
                    {editingServerId === s.id ? (
                      <div className="flex items-center gap-2">
                        <input
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                          className="rounded-md border border-gray-300 px-2 py-1 text-sm"
                        />
                        <button onClick={() => handleRename(s.id)} className="text-xs text-blue-600 hover:underline">Save</button>
                        <button onClick={() => setEditingServerId(null)} className="text-xs text-gray-500 hover:underline">Cancel</button>
                      </div>
                    ) : (
                      <Link href={`/servers/${s.id}`} className="text-blue-600 hover:underline">
                        {s.name}
                      </Link>
                    )}
                  </td>
                  <td className="py-2">
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${statusColor(s.status)}`}>
                      {s.status}
                    </span>
                  </td>
                  <td className="py-2 text-gray-600">{timeSince(s.lastHeartbeat)}</td>
                  <td className="py-2">
                    <div className="flex items-center gap-3">
                      <button
                        onClick={() => { setEditingServerId(s.id); setEditName(s.name); }}
                        className="rounded-md border border-blue-200 px-2 py-1 text-xs text-blue-600 hover:bg-blue-50"
                      >
                        Edit
                      </button>
                      <button
                        onClick={() => handleDeleteServer(s.id, s.name)}
                        className="rounded-md border border-red-200 px-2 py-1 text-xs text-red-600 hover:bg-red-50"
                      >
                        Delete
                      </button>
                      <button
                      onClick={async () => {
                      if (confirm(`Regenerate API key for "${s.name}"? The old key will stop working immediately.`)) {
                      const result = await apiClient.post<{ apiKey: string }>(`/servers/${s.id}/regenerate-key`, {});
                      setNewApiKey(result.apiKey);
                    }
                  }}
                      className="rounded-md border border-yellow-200 px-2 py-1 text-xs text-yellow-700 hover:bg-yellow-50"
                       >
                      Regenerate Key
                     </button>
                    </div>
                  </td>
                </tr>
              ))}
              {servers.length === 0 && (
                <tr>
                  <td colSpan={4} className="py-4 text-center text-gray-400">
                    No servers yet — add one above.
                  </td>
                </tr>
              )}
              {servers.length > 0 && !servers.some((s) => matchesFilter(s, filter)) && (
                <tr>
                  <td colSpan={4} className="py-4 text-center text-gray-400">
                    No {filter.toLowerCase()} servers.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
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