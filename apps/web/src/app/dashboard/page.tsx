'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  ChevronRight,
  Server,
  ServerOff,
  ShieldCheck,
  Siren,
  UserPlus,
  type LucideIcon,
} from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';
import { ProtectedRoute } from '@/components/protected-route';
import { apiClient } from '@/lib/api-client';
import { describeAlert } from '@/lib/alert-details';
import { dateTime, timeAgo } from '@/lib/format';
import { SeverityBadge } from '@/components/ui/badges';
import { Card, EmptyState, PageHeader, Skeleton, SkeletonRows } from '@/components/ui/states';

interface Member {
  id: string;
  email: string;
  role: string;
  createdAt: string;
}
interface DashboardSummary {
  servers: { total: number; online: number; offline: number };
  openIncidents: number;
  activeRules: number;
}
// From GET /incidents (the same call the Incidents page makes): open alerts are taken from it,
// because the summary's recentAlerts are the newest 5 of any status.
interface IncidentWithAlerts {
  id: string;
  severity: string;
  alerts: {
    id: string;
    status: string;
    createdAt: string;
    details: unknown;
    rule: { name: string; ruleType: string };
    server: { name: string } | null;
  }[];
}

const ROLES = ['OWNER', 'ADMIN', 'SECURITY_ANALYST', 'DEVOPS_ENGINEER', 'DEVELOPER', 'VIEWER'];
const REFRESH_MS = 15000;
const OPEN_ALERTS_SHOWN = 6;

const INPUT =
  'rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20';

function StatCard({
  href,
  label,
  value,
  suffix,
  caption,
  icon: Icon,
  tone,
  highlight,
}: {
  href: string;
  label: string;
  value: number;
  suffix?: string;
  caption: string;
  icon: LucideIcon;
  tone: 'emerald' | 'red' | 'indigo' | 'orange';
  highlight: boolean; // colour the number when it needs attention
}) {
  const tile = {
    emerald: 'bg-emerald-50 text-emerald-600',
    red: 'bg-red-50 text-red-600',
    indigo: 'bg-indigo-50 text-indigo-600',
    orange: 'bg-orange-50 text-orange-600',
  }[tone];
  const number = { emerald: 'text-emerald-600', red: 'text-red-600', indigo: 'text-indigo-600', orange: 'text-orange-600' }[tone];
  return (
    <Link
      href={href}
      className="group flex h-full flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:-translate-y-0.5 hover:border-indigo-200 hover:shadow-md"
    >
      <div className="flex items-start justify-between">
        <p className="text-sm font-medium text-slate-500">{label}</p>
        <span className={`flex size-10 items-center justify-center rounded-lg ${tile}`}>
          <Icon className="size-5" aria-hidden />
        </span>
      </div>
      <p className={`mt-3 text-3xl font-semibold tabular-nums ${highlight ? number : 'text-slate-900'}`}>
        {value}
        {suffix && <span className="text-base font-normal text-slate-400"> {suffix}</span>}
      </p>
      <p className="mt-1 flex items-center justify-between text-xs text-slate-500">
        {caption}
        <ChevronRight className="size-4 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-indigo-500" aria-hidden />
      </p>
    </Link>
  );
}

function DashboardContent() {
  const { user } = useAuth();
  const [members, setMembers] = useState<Member[]>([]);
  const [error, setError] = useState('');
  const [showInviteForm, setShowInviteForm] = useState(false);
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState('DEVELOPER');
  const [inviting, setInviting] = useState(false);
  const [inviteLink, setInviteLink] = useState<string | null>(null);

  function loadMembers() {
    apiClient
      .get<Member[]>('/organizations/members')
      .then(setMembers)
      .catch((err) => setError(err.message));
  }

  useEffect(() => {
    loadMembers();
  }, []);

  async function handleInvite(e: React.FormEvent) {
    e.preventDefault();
    setInviting(true);
    setError('');
    try {
      const result = await apiClient.post<{ inviteLink: string }>('/organizations/invitations', {
        email: inviteEmail,
        role: inviteRole,
      });
      setInviteLink(result.inviteLink);
      setInviteEmail('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create invitation');
    } finally {
      setInviting(false);
    }
  }

  async function handleRoleChange(memberId: string, newRole: string) {
    try {
      await apiClient.patch(`/organizations/members/${memberId}/role`, { role: newRole });
      loadMembers();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update role');
    }
  }

  const canManageMembers = user?.role === 'OWNER' || user?.role === 'ADMIN';

  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [incidents, setIncidents] = useState<IncidentWithAlerts[] | null>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);

  // Cards and open alerts refresh every 15 s, so a live demo shows new alerts without a reload.
  useEffect(() => {
    function refresh() {
      apiClient
        .get<DashboardSummary>('/incidents/dashboard-summary')
        .then((s) => {
          setSummary(s);
          setUpdatedAt(new Date());
        })
        .catch(() => setSummary(null));
      apiClient
        .get<IncidentWithAlerts[]>('/incidents')
        .then(setIncidents)
        .catch(() => setIncidents([]));
    }
    refresh();
    const interval = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(interval);
  }, []);

  const openAlerts = (incidents ?? [])
    .flatMap((inc) =>
      inc.alerts
        .filter((a) => a.status === 'OPEN')
        .map((a) => ({ ...a, incidentId: inc.id, severity: inc.severity })),
    )
    .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime());

  return (
    <div className="p-6 lg:p-8">
      <div className="mx-auto max-w-6xl">
        <PageHeader
          title="Dashboard"
          description="Live overview of your servers, incidents and detection rules."
          actions={
            updatedAt && (
              <span className="flex items-center gap-2 text-xs text-slate-500">
                <span className="size-2 animate-pulse rounded-full bg-emerald-500" aria-hidden />
                Live · updated {updatedAt.toLocaleTimeString()}
              </span>
            )
          }
        />

        {error && <p className="mb-4 rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">{error}</p>}

        {inviteLink && (
          <div className="mb-6 rounded-xl border border-amber-200 bg-amber-50 p-4">
            <p className="text-sm font-medium text-amber-900">Invitation created. Share this link:</p>
            <code className="mt-2 block break-all rounded-lg bg-white p-2 text-xs text-slate-700">{inviteLink}</code>
            <button onClick={() => setInviteLink(null)} className="mt-2 text-xs font-medium text-amber-800 underline">
              Dismiss
            </button>
          </div>
        )}

        <div className="mb-6 grid auto-rows-fr grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {summary ? (
            <>
              <StatCard
                href="/servers"
                label="Servers Online"
                value={summary.servers.online}
                suffix={`/ ${summary.servers.total}`}
                caption="Reporting metrics now"
                icon={Server}
                tone="emerald"
                highlight={summary.servers.online > 0}
              />
              <StatCard
                href="/incidents?status=OPEN"
                label="Open Incidents"
                value={summary.openIncidents}
                caption="Open or being investigated"
                icon={Siren}
                tone="red"
                highlight={summary.openIncidents > 0}
              />
              <StatCard
                href="/rules"
                label="Active Rules"
                value={summary.activeRules}
                caption="SIEM and LSTM detection"
                icon={ShieldCheck}
                tone="indigo"
                highlight
              />
              <StatCard
                href="/servers?status=OFFLINE"
                label="Servers Offline"
                value={summary.servers.offline}
                caption="Not reporting"
                icon={ServerOff}
                tone="orange"
                highlight={summary.servers.offline > 0}
              />
            </>
          ) : (
            Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-36 rounded-xl" />)
          )}
        </div>

        <Card className="mb-6 overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-semibold text-slate-900">Open Alerts</h2>
              {incidents && (
                <span className="rounded-full bg-red-50 px-2 py-0.5 text-xs font-medium text-red-700">{openAlerts.length}</span>
              )}
            </div>
            <Link href="/incidents" className="text-sm font-medium text-indigo-600 hover:text-indigo-700">
              View all incidents →
            </Link>
          </div>

          {incidents === null ? (
            <SkeletonRows rows={3} />
          ) : openAlerts.length === 0 ? (
            <EmptyState
              icon={ShieldCheck}
              tone="emerald"
              title="No open alerts, all clear"
              hint="New alerts appear here within about a minute of being raised."
            />
          ) : (
            <ul className="divide-y divide-slate-100">
              {openAlerts.slice(0, OPEN_ALERTS_SHOWN).map((a) => (
                <li key={a.id}>
                  <Link
                    href={`/incidents?incident=${a.incidentId}`}
                    className="flex items-center gap-4 px-5 py-3 transition-colors hover:bg-slate-50"
                  >
                    <SeverityBadge severity={a.severity} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium text-slate-900">
                        {a.rule.name}
                        {a.server && <span className="font-normal text-slate-500"> · {a.server.name}</span>}
                      </p>
                      <p className="truncate text-xs text-slate-500">{describeAlert(a.rule.ruleType, a.details)}</p>
                    </div>
                    <span className="shrink-0 text-xs text-slate-500" title={dateTime(a.createdAt)}>
                      {timeAgo(a.createdAt)}
                    </span>
                    <ChevronRight className="size-4 shrink-0 text-slate-300" aria-hidden />
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {openAlerts.length > OPEN_ALERTS_SHOWN && (
            <p className="border-t border-slate-100 px-5 py-2 text-xs text-slate-500">
              Showing the newest {OPEN_ALERTS_SHOWN} of {openAlerts.length} open alerts.
            </p>
          )}
        </Card>

        <Card>
          <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
            <h2 className="text-base font-semibold text-slate-900">Organization Members</h2>
            {canManageMembers && (
              <button
                onClick={() => setShowInviteForm(!showInviteForm)}
                className="flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white shadow-sm hover:bg-indigo-700"
              >
                <UserPlus className="size-4" aria-hidden />
                Invite Member
              </button>
            )}
          </div>

          {showInviteForm && (
            <form onSubmit={handleInvite} className="flex flex-wrap items-end gap-3 border-b border-slate-100 bg-slate-50 px-5 py-4">
              <div className="min-w-56 flex-1">
                <label className="block text-xs font-medium text-slate-600">Email</label>
                <input
                  type="email"
                  required
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  className={`mt-1 w-full bg-white ${INPUT}`}
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600">Role</label>
                <select
                  value={inviteRole}
                  onChange={(e) => setInviteRole(e.target.value)}
                  className={`mt-1 bg-white ${INPUT}`}
                >
                  {ROLES.filter((r) => r !== 'OWNER').map((r) => (
                    <option key={r} value={r}>{r}</option>
                  ))}
                </select>
              </div>
              <button
                type="submit"
                disabled={inviting}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
              >
                {inviting ? 'Sending...' : 'Send Invite'}
              </button>
            </form>
          )}

          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs font-medium uppercase tracking-wide text-slate-500">
                <th className="px-5 py-3">Email</th>
                <th className="px-5 py-3">Role</th>
                <th className="px-5 py-3">Joined</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {members.map((m) => (
                <tr key={m.id} className="hover:bg-slate-50">
                  <td className="px-5 py-3 text-slate-900">{m.email}</td>
                  <td className="px-5 py-3">
                    {canManageMembers && m.role !== 'OWNER' ? (
                      <select
                        value={m.role}
                        onChange={(e) => handleRoleChange(m.id, e.target.value)}
                        className="rounded-lg border border-slate-300 bg-white px-2 py-1 text-xs focus:border-indigo-500 focus:outline-none"
                      >
                        {ROLES.filter((r) => r !== 'OWNER').map((r) => (
                          <option key={r} value={r}>{r}</option>
                        ))}
                      </select>
                    ) : (
                      <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700">{m.role}</span>
                    )}
                  </td>
                  <td className="px-5 py-3 text-slate-500">{new Date(m.createdAt).toLocaleDateString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      </div>
    </div>
  );
}

export default function DashboardPage() {
  return (
    <ProtectedRoute>
      <DashboardContent />
    </ProtectedRoute>
  );
}
