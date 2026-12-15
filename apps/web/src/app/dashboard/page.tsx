'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  ArrowUpRight,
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
import { FIELD, INPUT, LABEL, TABLE, TD, TH, THEAD_ROW, TR } from '@/components/ui/styles';
import { roleLabel } from '@/components/app-shell';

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

/** "Good morning" / "Good afternoon" / "Good evening" from the browser's clock. */
function greeting(now: Date) {
  const h = now.getHours();
  if (h < 12) return 'Good morning.';
  if (h < 18) return 'Good afternoon.';
  return 'Good evening.';
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`;
}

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
  tone: 'emerald' | 'red' | 'accent' | 'ink';
  highlight: boolean; // colour the number and dot when it needs attention (or, for emerald, is healthy)
}) {
  const number = { emerald: 'text-emerald-600', red: 'text-red-600', accent: 'text-indigo-600', ink: 'text-slate-900' }[tone];
  const dot = { emerald: 'bg-emerald-500', red: 'bg-red-500', accent: 'bg-indigo-600', ink: 'bg-slate-400' }[tone];
  return (
    <Link
      href={href}
      className="group flex h-full flex-col justify-between rounded-2xl border border-slate-200 bg-white p-6 shadow-xs transition hover:-translate-y-0.5 hover:border-slate-300 hover:shadow-md hover:shadow-slate-900/5"
    >
      <div className="flex items-center justify-between">
        <p className="text-sm font-medium text-slate-600">{label}</p>
        <span className="flex size-9 items-center justify-center rounded-full bg-slate-900 text-indigo-400">
          <Icon className="size-4" aria-hidden />
        </span>
      </div>
      <p className={`mt-6 text-4xl font-semibold tracking-[-0.04em] tabular-nums ${highlight ? number : 'text-slate-900'}`}>
        {value}
        {suffix && <span className="ml-1 text-lg font-normal tracking-normal text-slate-400">{suffix}</span>}
      </p>
      <p className="mt-2 flex items-center justify-between gap-2 text-xs text-slate-500">
        <span className="flex items-center gap-1.5">
          <span className={`size-1.5 rounded-full ${highlight ? dot : 'bg-slate-300'}`} aria-hidden />
          {caption}
        </span>
        <ArrowUpRight
          className="size-4 text-slate-300 transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-indigo-600"
          aria-hidden
        />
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

  // Headline built only from real numbers: "All quiet." when nothing is open.
  const headline =
    summary === null ? undefined : summary.openIncidents === 0 ? 'All quiet.' : `${plural(summary.openIncidents, 'open incident')}.`;
  const overview =
    summary === null
      ? 'Live overview of your servers, incidents and detection rules.'
      : `${summary.servers.online} of ${plural(summary.servers.total, 'server')} online · ${plural(summary.activeRules, 'active rule')} watching them.`;

  return (
    <div className="p-6 lg:p-10">
      <div className="mx-auto max-w-6xl">
        <PageHeader
          eyebrow="Dashboard"
          title={greeting(new Date())}
          accent={headline}
          description={overview}
          actions={
            updatedAt && (
              <span className="flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-xs text-slate-600">
                <span className="relative flex size-2" aria-hidden>
                  <span className="absolute inset-0 animate-ping rounded-full bg-emerald-500/60" />
                  <span className="relative size-2 rounded-full bg-emerald-500" />
                </span>
                Live · updated <span className="font-mono">{updatedAt.toLocaleTimeString()}</span>
              </span>
            )
          }
        />

        {error && <p className="mb-6 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700">{error}</p>}

        {inviteLink && (
          <div className="mb-6 rounded-2xl border border-indigo-200 bg-indigo-50/60 p-5">
            <p className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <span className="size-1.5 rounded-full bg-indigo-600" aria-hidden />
              Invitation created. Share this link:
            </p>
            <code className="mt-3 block rounded-xl border border-slate-200 bg-white px-3 py-2 font-mono text-xs break-all text-slate-700">
              {inviteLink}
            </code>
            <button onClick={() => setInviteLink(null)} className="mt-3 text-xs font-medium text-indigo-600 hover:text-indigo-700">
              Dismiss
            </button>
          </div>
        )}

        <div className="mb-8 grid auto-rows-fr grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {summary ? (
            <>
              <StatCard
                href="/servers"
                label="Servers online"
                value={summary.servers.online}
                suffix={`/ ${summary.servers.total}`}
                caption="Reporting metrics now"
                icon={Server}
                tone="emerald"
                highlight={summary.servers.online > 0}
              />
              <StatCard
                href="/incidents?status=OPEN"
                label="Open incidents"
                value={summary.openIncidents}
                caption="Open or being investigated"
                icon={Siren}
                tone="accent"
                highlight={summary.openIncidents > 0}
              />
              <StatCard
                href="/rules"
                label="Active rules"
                value={summary.activeRules}
                caption="SIEM and LSTM detection"
                icon={ShieldCheck}
                tone="ink"
                highlight={false}
              />
              <StatCard
                href="/servers?status=OFFLINE"
                label="Servers offline"
                value={summary.servers.offline}
                caption="Not reporting"
                icon={ServerOff}
                tone="red"
                highlight={summary.servers.offline > 0}
              />
            </>
          ) : (
            Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-44 rounded-2xl" />)
          )}
        </div>

        <Card className="mb-8 overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-6 py-5">
            <div className="flex items-center gap-2.5">
              <h2 className="text-lg font-semibold tracking-[-0.02em] text-slate-900">
                Open <em className="accent-serif">alerts</em>
              </h2>
              {incidents && (
                <span
                  className={`rounded-full px-2 py-0.5 text-xs font-medium tabular-nums ring-1 ring-inset ${
                    openAlerts.length > 0 ? 'bg-indigo-50 text-indigo-700 ring-indigo-600/25' : 'bg-slate-100 text-slate-600 ring-slate-500/20'
                  }`}
                >
                  {openAlerts.length}
                </span>
              )}
            </div>
            <Link
              href="/incidents"
              className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-3.5 py-1.5 text-sm font-medium text-slate-700 transition-colors hover:border-slate-300 hover:text-slate-900"
            >
              View all incidents
              <ChevronRight className="size-4" aria-hidden />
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
                    className="group flex items-center gap-4 px-6 py-3.5 transition-colors hover:bg-slate-50"
                  >
                    <SeverityBadge severity={a.severity} />
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-medium tracking-[-0.01em] text-slate-900">
                        {a.rule.name}
                        {a.server && <span className="font-mono text-xs font-normal text-slate-500"> · {a.server.name}</span>}
                      </p>
                      <p className="mt-0.5 truncate text-xs text-slate-500">{describeAlert(a.rule.ruleType, a.details)}</p>
                    </div>
                    <span className="hidden shrink-0 font-mono text-xs text-slate-500 sm:inline" title={dateTime(a.createdAt)}>
                      {timeAgo(a.createdAt)}
                    </span>
                    <ChevronRight
                      className="size-4 shrink-0 text-slate-300 transition group-hover:translate-x-0.5 group-hover:text-indigo-600"
                      aria-hidden
                    />
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {openAlerts.length > OPEN_ALERTS_SHOWN && (
            <p className="border-t border-slate-100 bg-slate-50 px-6 py-2.5 text-xs text-slate-500">
              Showing the newest {OPEN_ALERTS_SHOWN} of {openAlerts.length} open alerts.
            </p>
          )}
        </Card>

        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-6 py-5">
            <div>
              <h2 className="text-lg font-semibold tracking-[-0.02em] text-slate-900">
                Your <em className="accent-serif">team</em>
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                {plural(members.length, 'member')} in this organization
              </p>
            </div>
            {canManageMembers && (
              <button
                onClick={() => setShowInviteForm(!showInviteForm)}
                aria-expanded={showInviteForm}
                className="flex items-center gap-1.5 rounded-full bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition-colors hover:bg-indigo-700"
              >
                <UserPlus className="size-4" aria-hidden />
                Invite member
              </button>
            )}
          </div>

          {showInviteForm && (
            <form onSubmit={handleInvite} className="flex flex-wrap items-end gap-3 border-b border-slate-100 bg-slate-50 px-6 py-5">
              <div className="min-w-56 flex-1">
                <label htmlFor="invite-email" className={LABEL}>
                  Email
                </label>
                <input
                  id="invite-email"
                  type="email"
                  required
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                  placeholder="name@company.com"
                  className={FIELD}
                />
              </div>
              <div>
                <label htmlFor="invite-role" className={LABEL}>
                  Role
                </label>
                <select id="invite-role" value={inviteRole} onChange={(e) => setInviteRole(e.target.value)} className={`mt-1 ${INPUT}`}>
                  {ROLES.filter((r) => r !== 'OWNER').map((r) => (
                    <option key={r} value={r}>
                      {roleLabel(r)}
                    </option>
                  ))}
                </select>
              </div>
              <button
                type="submit"
                disabled={inviting}
                className="rounded-full bg-slate-900 px-5 py-2 text-sm font-medium text-slate-50 shadow-sm transition-opacity hover:opacity-90 disabled:opacity-50"
              >
                {inviting ? 'Sending...' : 'Send invite'}
              </button>
            </form>
          )}

          <div className="overflow-x-auto">
            <table className={TABLE}>
              <thead>
                <tr className={THEAD_ROW}>
                  <th className={TH}>Member</th>
                  <th className={TH}>Role</th>
                  <th className={`${TH} hidden sm:table-cell`}>Joined</th>
                </tr>
              </thead>
              <tbody>
                {members.map((m) => (
                  <tr key={m.id} className={TR}>
                    <td className={TD}>
                      <span className="flex items-center gap-3">
                        <span
                          className="flex size-8 shrink-0 items-center justify-center rounded-full bg-slate-900 text-xs font-semibold text-indigo-400"
                          aria-hidden
                        >
                          {m.email.charAt(0).toUpperCase()}
                        </span>
                        <span className="truncate text-slate-900">{m.email}</span>
                      </span>
                    </td>
                    <td className={TD}>
                      {canManageMembers && m.role !== 'OWNER' ? (
                        <select
                          value={m.role}
                          onChange={(e) => handleRoleChange(m.id, e.target.value)}
                          aria-label={`Role for ${m.email}`}
                          className="rounded-full border border-slate-300 bg-white px-3 py-1 text-xs text-slate-700 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 focus:outline-none"
                        >
                          {ROLES.filter((r) => r !== 'OWNER').map((r) => (
                            <option key={r} value={r}>
                              {roleLabel(r)}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${
                            m.role === 'OWNER' ? 'bg-slate-900 text-slate-50 ring-slate-900' : 'bg-slate-100 text-slate-600 ring-slate-500/20'
                          }`}
                        >
                          {roleLabel(m.role)}
                        </span>
                      )}
                    </td>
                    <td className={`${TD} hidden font-mono text-xs text-slate-500 sm:table-cell`}>
                      {new Date(m.createdAt).toLocaleDateString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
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
