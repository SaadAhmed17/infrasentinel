'use client';

import { Suspense, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import {
  CheckCircle2,
  ChevronDown,
  CircleDot,
  RotateCcw,
  Search,
  ShieldCheck,
  type LucideIcon,
} from 'lucide-react';
import { ProtectedRoute } from '@/components/protected-route';
import { apiClient } from '@/lib/api-client';
import { autoResolvedAt, describeAlert } from '@/lib/alert-details';
import { dateTime, timeAgo } from '@/lib/format';
import { AutoResolvedBadge, SeverityBadge, StatusBadge } from '@/components/ui/badges';
import { Card, EmptyState, PageHeader, SkeletonRows } from '@/components/ui/states';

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

const TAB_KEYS: TabKey[] = ['OPEN', 'INVESTIGATING', 'RESOLVED'];

const TABS: { key: TabKey; label: string; dot: string }[] = [
  { key: 'OPEN', label: 'Open', dot: 'bg-red-500' },
  { key: 'INVESTIGATING', label: 'Investigating', dot: 'bg-amber-500' },
  { key: 'RESOLVED', label: 'Resolved', dot: 'bg-emerald-500' },
];

const EMPTY: Record<TabKey, { icon: LucideIcon; title: string; hint: string; tone: 'slate' | 'emerald' }> = {
  OPEN: {
    icon: ShieldCheck,
    title: 'No open incidents',
    hint: 'When a rule or the LSTM model raises an alert, its incident appears here.',
    tone: 'emerald',
  },
  INVESTIGATING: {
    icon: Search,
    title: 'Nothing under investigation',
    hint: 'Open an incident and choose "Mark investigating" to move it here.',
    tone: 'slate',
  },
  RESOLVED: {
    icon: CheckCircle2,
    title: 'No resolved incidents yet',
    hint: 'Incidents closed by a person or by auto-resolve are listed here.',
    tone: 'slate',
  },
};

const ACTION =
  'inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium shadow-sm transition-colors';

function IncidentsContent() {
  // Links from the dashboard: ?status=OPEN opens that tab; ?incident=<id> opens the tab the
  // incident is in, expands it and scrolls to it.
  const params = useSearchParams();
  const linkedId = params.get('incident');
  const statusParam = params.get('status') as TabKey | null;

  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [loaded, setLoaded] = useState(false);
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
      .catch((err) => setError(err.message))
      .finally(() => setLoaded(true));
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
  const empty = EMPTY[activeTab];

  return (
    <div className="p-6 lg:p-8">
      <div className="mx-auto max-w-4xl">
        <PageHeader
          title="Incidents"
          description="Related alerts grouped into incidents. Open one to see its alerts and change its status."
        />

        {error && <p className="mb-4 rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">{error}</p>}

        <div className="mb-5 inline-flex flex-wrap gap-1 rounded-xl bg-slate-100 p-1" role="tablist">
          {TABS.map((tab) => {
            const active = activeTab === tab.key;
            return (
              <button
                key={tab.key}
                role="tab"
                aria-selected={active}
                onClick={() => { setActiveTab(tab.key); setExpandedId(null); }}
                className={`flex items-center gap-2 rounded-lg px-4 py-1.5 text-sm font-medium transition ${
                  active ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                <span className={`size-2 rounded-full ${tab.dot}`} aria-hidden />
                {tab.label}
                <span
                  className={`rounded-full px-1.5 text-xs tabular-nums ${
                    active ? 'bg-slate-100 text-slate-700' : 'text-slate-400'
                  }`}
                >
                  {counts[tab.key]}
                </span>
              </button>
            );
          })}
        </div>

        <div className="space-y-3">
          {!loaded ? (
            <Card>
              <SkeletonRows rows={4} />
            </Card>
          ) : visibleIncidents.length === 0 ? (
            <Card>
              <EmptyState icon={empty.icon} title={empty.title} hint={empty.hint} tone={empty.tone} />
            </Card>
          ) : (
            visibleIncidents.map((inc) => {
              const expanded = expandedId === inc.id;
              return (
                <div
                  key={inc.id}
                  id={`incident-${inc.id}`}
                  className={`overflow-hidden rounded-xl border bg-white shadow-sm transition ${
                    inc.id === linkedId ? 'border-indigo-300 ring-2 ring-indigo-400' : 'border-slate-200 hover:border-slate-300'
                  }`}
                >
                  <button
                    onClick={() => setExpandedId(expanded ? null : inc.id)}
                    aria-expanded={expanded}
                    className="flex w-full items-start gap-4 p-4 text-left"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-slate-900">{inc.title}</p>
                      <p className="mt-1 text-xs text-slate-500">
                        <span title={dateTime(inc.createdAt)}>Opened {timeAgo(inc.createdAt)}</span>
                        <span className="mx-1.5 text-slate-300">·</span>
                        {inc.alerts.length} alert{inc.alerts.length === 1 ? '' : 's'}
                        {inc.resolvedAt && (
                          <>
                            <span className="mx-1.5 text-slate-300">·</span>
                            <span title={dateTime(inc.resolvedAt)}>Resolved {timeAgo(inc.resolvedAt)}</span>
                          </>
                        )}
                      </p>
                    </div>
                    <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
                      <SeverityBadge severity={inc.severity} />
                      <StatusBadge status={inc.status} />
                      {wasAutoResolved(inc) && (
                        <AutoResolvedBadge title="Closed automatically: its condition was clear for 10 minutes" />
                      )}
                      <ChevronDown
                        className={`size-4 text-slate-400 transition-transform ${expanded ? 'rotate-180' : ''}`}
                        aria-hidden
                      />
                    </div>
                  </button>

                  {expanded && (
                    <div className="border-t border-slate-100 bg-slate-50/60 p-4">
                      <div className="mb-4 flex flex-wrap gap-2">
                        {inc.status !== 'INVESTIGATING' && (
                          <button
                            onClick={() => updateStatus(inc.id, 'INVESTIGATING')}
                            className={`${ACTION} border-amber-200 bg-white text-amber-700 hover:bg-amber-50`}
                          >
                            <Search className="size-3.5" aria-hidden />
                            Mark investigating
                          </button>
                        )}
                        {inc.status !== 'RESOLVED' && (
                          <button
                            onClick={() => updateStatus(inc.id, 'RESOLVED')}
                            className={`${ACTION} border-emerald-200 bg-white text-emerald-700 hover:bg-emerald-50`}
                          >
                            <CheckCircle2 className="size-3.5" aria-hidden />
                            Mark resolved
                          </button>
                        )}
                        {inc.status === 'RESOLVED' && (
                          <button
                            onClick={() => updateStatus(inc.id, 'OPEN')}
                            className={`${ACTION} border-slate-200 bg-white text-slate-700 hover:bg-slate-100`}
                          >
                            <RotateCcw className="size-3.5" aria-hidden />
                            Reopen
                          </button>
                        )}
                      </div>

                      <p className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">
                        Alerts in this incident
                      </p>
                      <ul className="space-y-2">
                        {inc.alerts.map((a) => {
                          const autoAt = autoResolvedAt(a.details);
                          return (
                            <li key={a.id} className="rounded-lg border border-slate-200 bg-white p-3 text-sm">
                              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                                <CircleDot className="size-3.5 text-slate-400" aria-hidden />
                                <span className="font-medium text-slate-900">{a.rule.name}</span>
                                {a.server && <span className="text-slate-500">· {a.server.name}</span>}
                                <span className="text-xs text-slate-400" title={dateTime(a.createdAt)}>
                                  · {timeAgo(a.createdAt)}
                                </span>
                                <span className="ml-auto">
                                  <StatusBadge status={a.status} />
                                </span>
                              </div>
                              <p className="mt-1.5 text-slate-700">{describeAlert(a.rule.ruleType, a.details)}</p>
                              {autoAt && (
                                <p className="mt-1 text-xs text-teal-700">Auto-resolved {autoAt.toLocaleString()}</p>
                              )}
                              <details className="mt-2">
                                <summary className="cursor-pointer text-xs text-slate-400 hover:text-slate-600">
                                  Raw details
                                </summary>
                                <pre className="mt-1 overflow-x-auto whitespace-pre-wrap rounded-md bg-slate-50 p-2 font-mono text-xs text-slate-600">
                                  {JSON.stringify(a.details, null, 2)}
                                </pre>
                              </details>
                            </li>
                          );
                        })}
                      </ul>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * IncidentsContent reads ?incident and ?status once, when it mounts. A link to this page from
 * this page (the alert bell) changes only the query, so the key makes React mount it afresh and
 * open the linked incident.
 */
function LinkedIncidents() {
  const params = useSearchParams();
  return <IncidentsContent key={params.toString()} />;
}

export default function IncidentsPage() {
  return (
    <ProtectedRoute>
      {/* useSearchParams needs a Suspense boundary in a statically built page */}
      <Suspense>
        <LinkedIncidents />
      </Suspense>
    </ProtectedRoute>
  );
}
