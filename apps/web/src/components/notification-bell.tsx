'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { Bell, CheckCheck, ChevronRight, ShieldCheck } from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';
import { apiClient } from '@/lib/api-client';
import { dateTime, timeAgo } from '@/lib/format';
import { SeverityBadge } from '@/components/ui/badges';

// From GET /incidents, the same call the dashboard and Incidents page make; the open alerts are
// taken from it, so the API needs no new endpoint.
interface IncidentWithAlerts {
  id: string;
  severity: string;
  alerts: {
    id: string;
    status: string;
    createdAt: string;
    rule: { name: string };
    server: { name: string } | null;
  }[];
}

interface OpenAlert {
  id: string;
  createdAt: string;
  ruleName: string;
  serverName: string | null;
  incidentId: string;
  severity: string;
}

const REFRESH_MS = 15000;
const SHOWN = 8;

/** localStorage key holding the time of the newest alert this user has marked as seen. */
function seenKey(userId: string) {
  return `alertsSeenAt:${userId}`;
}

/**
 * Bell in the top bar. The red number counts open alerts that arrived after the user last
 * pressed "Mark all as seen" (kept in this browser, per user). The list shows the newest open
 * alerts; clicking one opens its incident. Refreshes every 15 s.
 */
export function NotificationBell() {
  const { user } = useAuth();
  const userId = user?.userId ?? '';
  const [alerts, setAlerts] = useState<OpenAlert[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  // The bell only renders inside the signed-in shell, which is drawn in the browser, so
  // localStorage can be read on the first render.
  const [seenAt, setSeenAt] = useState(() =>
    typeof window === 'undefined' ? 0 : Number(localStorage.getItem(seenKey(userId)) ?? 0),
  );
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    function refresh() {
      apiClient
        .get<IncidentWithAlerts[]>('/incidents')
        .then((incidents) => {
          const list = incidents
            .flatMap((inc) =>
              inc.alerts
                .filter((a) => a.status === 'OPEN')
                .map((a) => ({
                  id: a.id,
                  createdAt: a.createdAt,
                  ruleName: a.rule.name,
                  serverName: a.server?.name ?? null,
                  incidentId: inc.id,
                  severity: inc.severity,
                })),
            )
            .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime());
          setAlerts(list);
          setFailed(false);
        })
        .catch(() => setFailed(true)); // keep the last list; the dropdown says it could not refresh
    }
    refresh();
    const interval = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(interval);
  }, []);

  // Close on a click outside the bell or its dropdown, and on Escape.
  useEffect(() => {
    if (!open) return;
    function onPointer(e: MouseEvent) {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') setOpen(false);
    }
    document.addEventListener('mousedown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onPointer);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const list = alerts ?? [];
  const isNew = (a: OpenAlert) => new Date(a.createdAt).getTime() > seenAt;
  const unseen = list.filter(isNew).length;

  function markAllSeen() {
    // The newest alert's own time (server clock), not the browser's, so a clock difference
    // between this computer and the API cannot hide a later alert.
    const newest = list.reduce((max, a) => Math.max(max, new Date(a.createdAt).getTime()), seenAt);
    setSeenAt(newest);
    try {
      localStorage.setItem(seenKey(userId), String(newest));
    } catch {
      // storage blocked: the count still clears until the page is reloaded
    }
  }

  return (
    <div ref={boxRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        className="relative rounded-full p-2 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900"
        aria-label={unseen > 0 ? `Alerts: ${unseen} new` : 'Alerts'}
        aria-haspopup="true"
        aria-expanded={open}
      >
        <Bell className="size-5" aria-hidden />
        {unseen > 0 && (
          <span className="absolute -top-0.5 -right-0.5 flex h-4.5 min-w-4.5 items-center justify-center rounded-full bg-indigo-600 px-1 text-[10px] font-semibold text-white ring-2 ring-slate-50">
            {unseen > 9 ? '9+' : unseen}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 z-50 mt-2 w-[22rem] max-w-[calc(100vw-2rem)] overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl shadow-slate-900/10">
          <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3.5">
            <div>
              <p className="flex items-center gap-2 text-sm font-semibold tracking-[-0.01em] text-slate-900">
                <span className="size-1.5 rounded-full bg-indigo-600" aria-hidden />
                Open alerts
              </p>
              <p className="mt-0.5 text-xs text-slate-500">
                {alerts === null ? 'Loading…' : `${list.length} open${unseen > 0 ? ` · ${unseen} new` : ''}`}
              </p>
            </div>
            <button
              type="button"
              onClick={markAllSeen}
              disabled={unseen === 0}
              className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-2.5 py-1 text-xs font-medium text-indigo-600 transition-colors hover:border-indigo-200 hover:bg-indigo-50 disabled:cursor-default disabled:border-transparent disabled:text-slate-400 disabled:hover:bg-transparent"
            >
              <CheckCheck className="size-3.5" aria-hidden />
              Mark all as seen
            </button>
          </div>

          {failed && (
            <p className="border-b border-slate-100 bg-amber-50 px-4 py-2 text-xs text-amber-800">
              Could not refresh alerts. Showing the last list.
            </p>
          )}

          {alerts !== null && list.length === 0 ? (
            <div className="flex flex-col items-center px-4 py-8 text-center">
              <span className="flex size-11 items-center justify-center rounded-full bg-emerald-50 text-emerald-600">
                <ShieldCheck className="size-5" aria-hidden />
              </span>
              <p className="mt-3 text-sm font-semibold tracking-[-0.01em] text-slate-900">No open alerts</p>
              <p className="mt-1 text-xs text-slate-500">Everything detected so far has been resolved.</p>
            </div>
          ) : (
            <ul className="max-h-96 divide-y divide-slate-100 overflow-y-auto">
              {list.slice(0, SHOWN).map((a) => {
                const fresh = isNew(a);
                return (
                  <li key={a.id}>
                    <Link
                      href={`/incidents?incident=${a.incidentId}`}
                      onClick={() => setOpen(false)}
                      className={`flex items-start gap-3 px-4 py-3 transition-colors hover:bg-slate-50 ${fresh ? 'bg-indigo-50/40' : ''}`}
                    >
                      <span
                        className={`mt-1.5 size-2 shrink-0 rounded-full ${fresh ? 'bg-indigo-600' : 'bg-transparent'}`}
                        title={fresh ? 'New' : undefined}
                        aria-hidden
                      />
                      <span className="min-w-0 flex-1">
                        <span className={`block truncate text-sm ${fresh ? 'font-semibold text-slate-900' : 'text-slate-700'}`}>
                          {a.ruleName}
                        </span>
                        <span className="mt-0.5 block truncate font-mono text-[11px] text-slate-500">
                          {a.serverName && `${a.serverName} · `}
                          <span title={dateTime(a.createdAt)}>{timeAgo(a.createdAt)}</span>
                        </span>
                      </span>
                      <SeverityBadge severity={a.severity} />
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}

          <Link
            href="/incidents?status=OPEN"
            onClick={() => setOpen(false)}
            className="flex items-center justify-center gap-1 border-t border-slate-100 bg-slate-50 px-4 py-3 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900"
          >
            {list.length > SHOWN ? `View all ${list.length} open alerts in Incidents` : 'Open the Incidents page'}
            <ChevronRight className="size-3.5" aria-hidden />
          </Link>
        </div>
      )}
    </div>
  );
}
