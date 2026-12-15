'use client';

import { useState } from 'react';
import { Bot, CheckCircle2, LayoutDashboard, Server, ServerOff, ShieldCheck, Siren, UserRound, type LucideIcon } from 'lucide-react';
import { SeverityBadge, StatusBadge, AutoResolvedBadge } from '@/components/ui/badges';

// A framed picture of three app screens for the home page. It is drawn with the app's own
// badges and colours, but every name and number in it is an example, not live data.

const TABS: { key: 'dashboard' | 'incident' | 'assistant'; label: string; icon: LucideIcon }[] = [
  { key: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { key: 'incident', label: 'Incident', icon: Siren },
  { key: 'assistant', label: 'Assistant', icon: Bot },
];

function DashboardView() {
  const tiles = [
    { label: 'Servers online', value: '5', suffix: '/ 6', icon: Server, tone: 'bg-emerald-50 text-emerald-600' },
    { label: 'Servers offline', value: '1', icon: ServerOff, tone: 'bg-red-50 text-red-600' },
    { label: 'Open incidents', value: '2', icon: Siren, tone: 'bg-orange-50 text-orange-600' },
    { label: 'Active rules', value: '8', icon: ShieldCheck, tone: 'bg-indigo-50 text-indigo-600' },
  ];
  const alerts = [
    { rule: 'LSTM anomaly detected', server: 'vm-03', time: 'just now', severity: 'HIGH' },
    { rule: 'High CPU usage', server: 'web-01', time: '4 min ago', severity: 'MEDIUM' },
    { rule: 'Server heartbeat missing', server: 'backup', time: '12 min ago', severity: 'CRITICAL' },
  ];
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {tiles.map(({ label, value, suffix, icon: Icon, tone }) => (
          <div key={label} className="rounded-lg border border-slate-200 bg-white p-3">
            <div className="flex items-start justify-between">
              <p className="text-[11px] font-medium text-slate-500">{label}</p>
              <span className={`flex size-7 items-center justify-center rounded-md ${tone}`}>
                <Icon className="size-4" />
              </span>
            </div>
            <p className="mt-1 text-xl font-semibold text-slate-900">
              {value}
              {suffix && <span className="text-xs font-normal text-slate-400"> {suffix}</span>}
            </p>
          </div>
        ))}
      </div>
      <div className="grid gap-3 md:grid-cols-5">
        <div className="rounded-lg border border-slate-200 bg-white p-3 md:col-span-3">
          <p className="text-[11px] font-medium text-slate-500">CPU and memory · vm-03</p>
          <svg viewBox="0 0 300 90" className="mt-2 h-24 w-full">
            {[22, 45, 68].map((y) => (
              <line key={y} x1="0" x2="300" y1={y} y2={y} stroke="currentColor" className="text-slate-100" strokeDasharray="3 3" />
            ))}
            <polyline fill="none" stroke="currentColor" className="text-slate-900" strokeWidth="2" points="0,62 25,60 50,63 75,58 100,60 125,56 150,59 175,22 190,18 205,30 225,55 250,57 275,54 300,56" />
            <polyline fill="none" stroke="currentColor" className="text-slate-400" strokeWidth="2" points="0,75 25,74 50,72 75,73 100,70 125,71 150,70 175,62 200,60 225,66 250,67 275,66 300,68" />
            <circle cx="190" cy="18" r="4.5" fill="currentColor" className="text-indigo-600" />
            <circle cx="190" cy="18" r="9" fill="none" stroke="currentColor" strokeOpacity="0.4" className="text-indigo-600" />
          </svg>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-3 md:col-span-2">
          <p className="text-[11px] font-medium text-slate-500">Open alerts</p>
          <ul className="mt-2 space-y-2">
            {alerts.map((a) => (
              <li key={a.rule} className="flex items-center justify-between gap-2">
                <span className="min-w-0">
                  <span className="block truncate text-xs font-medium text-slate-900">{a.rule}</span>
                  <span className="block text-[11px] text-slate-500">
                    {a.server} · {a.time}
                  </span>
                </span>
                <SeverityBadge severity={a.severity} />
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

function IncidentView() {
  const timeline = [
    { time: '14:00:10', text: 'Agent readings show CPU on web-01 climbing above 90 %', dot: 'bg-slate-400' },
    { time: '14:00:40', text: 'The LSTM marks the latest readings as unusual: alert opened', dot: 'bg-red-500' },
    { time: '14:01:00', text: 'The alert is grouped into a new incident for web-01', dot: 'bg-red-500' },
    { time: '14:06:00', text: 'CPU back to normal', dot: 'bg-emerald-500' },
    { time: '14:16:00', text: 'Clear for 10 minutes: the alert and the incident resolve themselves', dot: 'bg-emerald-500' },
  ];
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-slate-900">LSTM anomaly detected · web-01</p>
          <p className="text-xs text-slate-500">Opened 14:01 · 1 alert · Resolved 14:16</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <SeverityBadge severity="HIGH" />
          <StatusBadge status="RESOLVED" />
          <AutoResolvedBadge />
        </div>
      </div>
      <ol className="mt-4 space-y-3 border-l border-slate-200 pl-4">
        {timeline.map((t) => (
          <li key={t.time} className="relative">
            <span className={`absolute top-1.5 -left-[1.3rem] size-2 rounded-full ring-4 ring-card ${t.dot}`} />
            <p className="font-mono text-[11px] text-slate-400">{t.time}</p>
            <p className="text-xs text-slate-700">{t.text}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}

function AssistantView() {
  return (
    <div className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex justify-end gap-2">
        <p className="max-w-[80%] rounded-2xl rounded-tr-sm bg-indigo-600 px-3 py-2 text-xs text-white">
          Which incidents are still open right now?
        </p>
        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-500">
          <UserRound className="size-4" />
        </span>
      </div>
      <div className="flex gap-2">
        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-slate-900 text-indigo-400">
          <Bot className="size-4" />
        </span>
        <div className="max-w-[85%] rounded-2xl rounded-tl-sm bg-slate-100 px-3 py-2 text-xs text-slate-700">
          <p>2 incidents are open:</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-4">
            <li>vm-03 · today 14:31 UTC · LSTM anomaly detected · Open</li>
            <li>backup · today 14:20 UTC · Server heartbeat missing · Open</li>
          </ul>
          <p className="mt-2 flex items-center gap-1 text-[11px] text-slate-500">
            <CheckCircle2 className="size-3.5 text-emerald-500" /> Answered from your own incident history
          </p>
        </div>
      </div>
    </div>
  );
}

/** Three example app screens behind tabs, in a browser-style frame. */
export function ProductPreview() {
  const [tab, setTab] = useState<(typeof TABS)[number]['key']>('dashboard');
  return (
    <div className="relative">
      <div className="absolute -inset-6 rounded-[2rem] bg-indigo-400/10 blur-3xl" aria-hidden />
      <div className="relative overflow-hidden rounded-2xl border border-slate-200 bg-slate-50 shadow-2xl">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 bg-white px-4 py-2.5">
          <div className="flex items-center gap-1.5" aria-hidden>
            <span className="size-2.5 rounded-full bg-red-400" />
            <span className="size-2.5 rounded-full bg-amber-400" />
            <span className="size-2.5 rounded-full bg-emerald-400" />
          </div>
          <div role="tablist" aria-label="Example screens" className="flex gap-1 rounded-lg bg-slate-100 p-1">
            {TABS.map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                role="tab"
                type="button"
                aria-selected={tab === key}
                onClick={() => setTab(key)}
                className={`flex items-center gap-1.5 rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                  tab === key ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-900'
                }`}
              >
                <Icon className="size-3.5" aria-hidden />
                {label}
              </button>
            ))}
          </div>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-500">Illustration, not live data</span>
        </div>
        <div className="p-4 md:p-5" role="tabpanel">
          {tab === 'dashboard' && <DashboardView />}
          {tab === 'incident' && <IncidentView />}
          {tab === 'assistant' && <AssistantView />}
        </div>
      </div>
    </div>
  );
}
