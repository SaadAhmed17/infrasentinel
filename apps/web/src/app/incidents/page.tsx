'use client';

import { Suspense, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { ProtectedRoute } from '@/components/protected-route';
import { apiClient } from '@/lib/api-client';
import { autoResolvedAt, describeAlert } from '@/lib/alert-details';

interface Alert {
  id: string;
  status: string;
  details: Record<string, unknown>;
  rule: { name: string; ruleType: string };
  server: { name: string } | null;
  createdAt: string;
}

interface Incident {
  id: string;
  title: string;
  severity: string;
  status: string;
  alerts: Alert[];
  createdAt: string;
  resolvedAt: string | null;
}

/** Closed by auto-resolve, not by a person: the API resolves the incident in the same step
 *  (same timestamp) as its last alert. A manual resolve gets its own timestamp. */
function wasAutoResolved(inc: Incident): boolean {
  if (inc.status !== 'RESOLVED' || !inc.resolvedAt) return false;
  const times = inc.alerts.map((a) => autoResolvedAt(a.details)?.getTime() ?? NaN);
  if (times.length === 0 || times.some(Number.isNaN)) return false;
  return Math.max(...times) === new Date(inc.resolvedAt).getTime();
}

type TabKey = 'OPEN' | 'INVESTIGATING' | 'RESOLVED';

function severityColor(s: string) {
  switch (s) {
    case 'CRITICAL': return 'bg-red-100 text-red-700';
    case 'HIGH': return 'bg-orange-100 text-orange-700';
    case 'MEDIUM': return 'bg-yellow-100 text-yellow-700';
    default: return 'bg-gray-100 text-gray-600';
  }
}

function statusColor(s: string) {
  switch (s) {
    case 'RESOLVED': return 'bg-green-100 text-green-700';
    case 'INVESTIGATING': return 'bg-blue-100 text-blue-700';
    default: return 'bg-red-100 text-red-700';
  }
}

const TAB_KEYS: TabKey[] = ['OPEN', 'INVESTIGATING', 'RESOLVED'];

function IncidentsContent() {
  // Links from the dashboard: ?status=OPEN opens that tab; ?incident=<id> opens the tab the
  // incident is in, expands it and scrolls to it.
  const params = useSearchParams();
  const linkedId = params.get('incident');
  const statusParam = params.get('status') as TabKey | null;

  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [activeTab, setActiveTab] = useState<TabKey>(
    statusParam && TAB_KEYS.includes(statusParam) ? statusParam : 'OPEN',
  );
  const [expandedId, setExpandedId] = useState<string | null>(linkedId);
  const [error, setError] = useState('');
  const linkedTabSet = useRef(false);
  const linkedScrolled = useRef(false);

  function loadIncidents() {
    apiClient
      .get<Incident[]>('/incidents')
      .then((list) => {
        setIncidents(list);
        const linked = linkedId ? list.find((i) => i.id === linkedId) : undefined;
        if (linked && !linkedTabSet.current) {
          linkedTabSet.current = true;
          setActiveTab(linked.status as TabKey);
        }
      })
      .catch((err) => setError(err.message));
  }

  useEffect(() => {
    loadIncidents();
    const interval = setInterval(loadIncidents, 15000);
    return () => clearInterval(interval);
    // loads once on mount and then every 15 s; the linked incident comes from the URL at mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Once the linked incident is on screen, scroll it into view (only the first time).
  useEffect(() => {
    if (!linkedId || linkedScrolled.current) return;
    const el = document.getElementById(`incident-${linkedId}`);
    if (el) {
      linkedScrolled.current = true;
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  }, [incidents, activeTab, linkedId]);

  async function updateStatus(incidentId: string, status: string) {
    await apiClient.patch(`/incidents/${incidentId}/status`, { status });
    loadIncidents();
  }

  const counts: Record<TabKey, number> = {
    OPEN: incidents.filter((i) => i.status === 'OPEN').length,
    INVESTIGATING: incidents.filter((i) => i.status === 'INVESTIGATING').length,
    RESOLVED: incidents.filter((i) => i.status === 'RESOLVED').length,
  };

  const visibleIncidents = incidents.filter((i) => i.status === activeTab);

  const TABS: { key: TabKey; label: string }[] = [
    { key: 'OPEN', label: 'Open' },
    { key: 'INVESTIGATING', label: 'Investigating' },
    { key: 'RESOLVED', label: 'Resolved' },
  ];

  return (
    <div className="p-6 lg:p-8">
      <div className="mx-auto max-w-3xl">
        <h1 className="mb-6 text-xl font-semibold">Incidents</h1>

        {error && <p className="mb-4 text-sm text-red-600">{error}</p>}

        <div className="mb-4 flex gap-1 border-b">
          {TABS.map((tab) => (
            <button
              key={tab.key}
              onClick={() => { setActiveTab(tab.key); setExpandedId(null); }}
              className={`border-b-2 px-4 py-2 text-sm font-medium transition-colors ${
                activeTab === tab.key
                  ? 'border-blue-600 text-blue-600'
                  : 'border-transparent text-gray-500 hover:text-gray-700'
              }`}
            >
              {tab.label} <span className="ml-1 text-xs text-gray-400">({counts[tab.key]})</span>
            </button>
          ))}
        </div>

        <div className="space-y-3">
          {visibleIncidents.map((inc) => (
            <div
              key={inc.id}
              id={`incident-${inc.id}`}
              className={`rounded-lg border bg-white shadow-sm ${inc.id === linkedId ? 'ring-2 ring-indigo-400' : ''}`}
            >
              <button
                onClick={() => setExpandedId(expandedId === inc.id ? null : inc.id)}
                className="flex w-full items-center justify-between p-4 text-left"
              >
                <div>
                  <p className="font-medium">{inc.title}</p>
                  <p className="text-xs text-gray-500">{new Date(inc.createdAt).toLocaleString()}</p>
                </div>
                <div className="flex items-center gap-2">
                  <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${severityColor(inc.severity)}`}>{inc.severity}</span>
                  <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${statusColor(inc.status)}`}>{inc.status}</span>
                  {wasAutoResolved(inc) && (
                    <span
                      title="Closed automatically: its condition was clear for 10 minutes"
                      className="rounded-full bg-teal-50 px-2 py-0.5 text-xs font-medium text-teal-700"
                    >
                      Auto-resolved
                    </span>
                  )}
                </div>
              </button>

              {expandedId === inc.id && (
                <div className="border-t p-4">
                  <div className="mb-3 flex gap-2">
                    {inc.status !== 'INVESTIGATING' && (
                      <button onClick={() => updateStatus(inc.id, 'INVESTIGATING')} className="rounded-md border px-3 py-1 text-xs hover:bg-gray-50">
                        Mark investigating
                      </button>
                    )}
                    {inc.status !== 'RESOLVED' && (
                      <button onClick={() => updateStatus(inc.id, 'RESOLVED')} className="rounded-md border px-3 py-1 text-xs hover:bg-gray-50">
                        Mark resolved
                      </button>
                    )}
                    {inc.status === 'RESOLVED' && (
                      <button onClick={() => updateStatus(inc.id, 'OPEN')} className="rounded-md border px-3 py-1 text-xs hover:bg-gray-50">
                        Reopen
                      </button>
                    )}
                  </div>
                  <p className="mb-2 text-xs font-medium text-gray-500">Alerts in this incident:</p>
                  <ul className="space-y-2">
                    {inc.alerts.map((a) => {
                      const autoAt = autoResolvedAt(a.details);
                      return (
                        <li key={a.id} className="rounded-md bg-gray-50 p-2 text-xs">
                          <span className="font-medium">{a.rule.name}</span>
                          {a.server && <span className="text-gray-500"> · {a.server.name}</span>}
                          <span className="text-gray-400"> · {new Date(a.createdAt).toLocaleString()}</span>
                          <p className="mt-1 text-gray-700">{describeAlert(a.rule.ruleType, a.details)}</p>
                          {autoAt && (
                            <p className="mt-1 text-teal-700">Auto-resolved {autoAt.toLocaleString()}</p>
                          )}
                          <details className="mt-1">
                            <summary className="cursor-pointer text-gray-400">Raw details</summary>
                            <pre className="mt-1 whitespace-pre-wrap text-gray-500">{JSON.stringify(a.details, null, 2)}</pre>
                          </details>
                        </li>
                      );
                    })}
                  </ul>
                </div>
              )}
            </div>
          ))}
          {visibleIncidents.length === 0 && (
            <div className="rounded-lg border bg-white p-6 text-center text-gray-400 shadow-sm">
              No {activeTab.toLowerCase()} incidents.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default function IncidentsPage() {
  return (
    <ProtectedRoute>
      {/* useSearchParams needs a Suspense boundary in a statically built page */}
      <Suspense>
        <IncidentsContent />
      </Suspense>
    </ProtectedRoute>
  );
}