// Status and severity pills used on every page, so colours mean the same thing everywhere.
// Severity (Ledger): critical = filled orange, high = orange outline, medium = amber, low = stone.
// Status: red = open / offline, amber = being worked on, green = resolved / online.

const BASE = 'inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset whitespace-nowrap';

const SEVERITY: Record<string, string> = {
  CRITICAL: 'bg-indigo-600 text-white ring-indigo-600',
  HIGH: 'bg-white text-indigo-600 ring-indigo-600/50',
  MEDIUM: 'bg-amber-50 text-amber-700 ring-amber-600/25',
  LOW: 'bg-slate-100 text-slate-600 ring-slate-500/20',
};

export function SeverityBadge({ severity }: { severity: string }) {
  return <span className={`${BASE} ${SEVERITY[severity] ?? SEVERITY.LOW}`}>{severity}</span>;
}

// Incident statuses (OPEN, INVESTIGATING, RESOLVED) and alert statuses (OPEN, ACKNOWLEDGED, RESOLVED).
const STATUS: Record<string, { cls: string; dot: string; label: string }> = {
  OPEN: { cls: 'bg-red-50 text-red-700 ring-red-600/20', dot: 'bg-red-500', label: 'Open' },
  INVESTIGATING: { cls: 'bg-amber-50 text-amber-700 ring-amber-600/25', dot: 'bg-amber-500', label: 'Investigating' },
  ACKNOWLEDGED: { cls: 'bg-amber-50 text-amber-700 ring-amber-600/25', dot: 'bg-amber-500', label: 'Acknowledged' },
  RESOLVED: { cls: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20', dot: 'bg-emerald-500', label: 'Resolved' },
};

export function StatusBadge({ status }: { status: string }) {
  const s = STATUS[status] ?? { cls: 'bg-slate-50 text-slate-600 ring-slate-500/20', dot: 'bg-slate-400', label: status };
  return (
    <span className={`${BASE} ${s.cls}`}>
      <span className={`size-1.5 rounded-full ${s.dot}`} aria-hidden />
      {s.label}
    </span>
  );
}

export function AutoResolvedBadge({ title }: { title?: string }) {
  return (
    <span title={title} className={`${BASE} bg-white text-teal-700 ring-teal-600/40`}>
      Auto-resolved
    </span>
  );
}

const SERVER: Record<string, { cls: string; dot: string; label: string }> = {
  ONLINE: { cls: 'bg-emerald-50 text-emerald-700 ring-emerald-600/20', dot: 'bg-emerald-500 animate-pulse', label: 'Online' },
  OFFLINE: { cls: 'bg-red-50 text-red-700 ring-red-600/20', dot: 'bg-red-500', label: 'Offline' },
  UNKNOWN: { cls: 'bg-slate-50 text-slate-600 ring-slate-500/20', dot: 'bg-slate-400', label: 'Unknown' },
};

export function ServerStatusBadge({ status }: { status: string }) {
  const s = SERVER[status] ?? SERVER.UNKNOWN;
  return (
    <span className={`${BASE} ${s.cls}`}>
      <span className={`size-1.5 rounded-full ${s.dot}`} aria-hidden />
      {s.label}
    </span>
  );
}
