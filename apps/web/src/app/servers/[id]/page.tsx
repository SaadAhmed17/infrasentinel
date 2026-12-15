'use client';

import { useCallback, useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { Activity, ArrowLeft, BrainCircuit, Cpu, Gauge, HardDrive, MemoryStick, type LucideIcon } from 'lucide-react';
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend, ResponsiveContainer } from 'recharts';
import { ProtectedRoute } from '@/components/protected-route';
import { apiClient } from '@/lib/api-client';
import { dateTime, timeAgo } from '@/lib/format';
import { ServerStatusBadge } from '@/components/ui/badges';
import { Card, EmptyState, PageHeader, Skeleton } from '@/components/ui/states';

interface Metric {
  id: string;
  cpuUsage: number;
  memUsage: number;
  diskUsage: number;
  networkIn: number | null;
  networkOut: number | null;
  diskReadRate: number | null;
  diskWriteRate: number | null;
  processCount: number | null;
  loadAverage: number | null;
  timestamp: string;
}

interface ServerDetail {
  server: { id: string; name: string; status: string; lastHeartbeat: string | null };
  metrics: Metric[];
}
interface AnomalyScore {
  reconstructionError?: number;
  threshold?: number;
  isAnomaly?: boolean;
  error?: string;
}

// Ledger chart colours: ink, then warm greys. Orange is kept for anomalies. They are theme
// variables, so the lines turn light on the dark theme.
const COLORS = {
  ink: 'var(--color-slate-900)',
  grey: 'var(--color-slate-500)',
  sand: 'var(--color-slate-300)',
};
const AXIS_TICK = { fontSize: 11, fill: 'var(--color-slate-500)' };
// CSS variables, so the tooltip follows the light or dark theme (white with a light border in light).
const TOOLTIP_STYLE = {
  borderRadius: 12,
  borderColor: 'var(--color-slate-200)',
  backgroundColor: 'var(--card)',
  fontSize: 12,
};

// Legend labels in normal muted text: by default they take the line colour, and the light sand
// line ("Disk") made its label almost unreadable. The circle icon still shows the line colour.
function legendLabel(value: string) {
  return <span style={{ color: 'var(--color-slate-600)' }}>{value}</span>;
}

/** Bytes per second in a short readable form, for the network and disk axes. */
function rate(bytes: number) {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB/s`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB/s`;
  return `${Math.round(bytes)} B/s`;
}

function ChartCard({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <Card className="p-6">
      <div className="mb-5">
        <h2 className="text-lg font-semibold tracking-[-0.02em] text-slate-900">{title}</h2>
        {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
      </div>
      {children}
    </Card>
  );
}

function LatestTile({ label, value, icon: Icon }: { label: string; value: string; icon: LucideIcon }) {
  return (
    <Card className="flex flex-col justify-between p-5">
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm font-medium text-slate-600">{label}</p>
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-slate-900 text-indigo-400">
          <Icon className="size-4" aria-hidden />
        </span>
      </div>
      <p className="mt-4 text-3xl font-semibold tracking-[-0.04em] text-slate-900 tabular-nums sm:text-4xl">{value}</p>
    </Card>
  );
}

function LstmPanel({ score }: { score: AnomalyScore | null }) {
  if (!score || score.error || score.reconstructionError === undefined || !score.threshold) {
    return (
      <Card className="flex items-center gap-3 p-5 text-sm text-slate-500">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-slate-100 text-slate-400">
          <BrainCircuit className="size-4" aria-hidden />
        </span>
        LSTM anomaly score is not available for this server right now.
      </Card>
    );
  }
  const ratio = score.reconstructionError / score.threshold;
  const anomaly = !!score.isAnomaly;
  // Featured card: ink when normal, the orange accent when the model flags an anomaly.
  const muted = anomaly ? 'text-indigo-100' : 'text-slate-400';
  return (
    <div
      className={`rounded-2xl p-6 shadow-sm ${anomaly ? 'bg-indigo-600 text-white' : 'bg-slate-900 text-slate-50'}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          <span
            className={`flex size-10 shrink-0 items-center justify-center rounded-full ${
              anomaly ? 'bg-white/20 text-white' : 'bg-slate-800 text-indigo-400'
            }`}
          >
            <BrainCircuit className="size-5" aria-hidden />
          </span>
          <div>
            <p className={`flex items-center gap-2 text-xs font-medium ${muted}`}>
              <span className={`size-1.5 rounded-full ${anomaly ? 'bg-white' : 'bg-indigo-500'}`} aria-hidden />
              LSTM anomaly detection
            </p>
            <p className="mt-0.5 text-xl font-semibold tracking-[-0.02em]">
              {anomaly ? (
                <>
                  Anomaly <em className="font-serif font-normal italic">detected</em>
                </>
              ) : (
                <>
                  Normal <em className="accent-serif">behaviour</em>
                </>
              )}
            </p>
          </div>
        </div>
        <p className="text-4xl font-semibold tracking-[-0.04em] tabular-nums">
          {Math.round(ratio * 100)}
          <span className={`ml-0.5 text-lg font-normal tracking-normal ${muted}`}>%</span>
        </p>
      </div>
      <div
        className={`mt-5 h-2 overflow-hidden rounded-full ${anomaly ? 'bg-white/25' : 'bg-slate-700'}`}
        title={`${Math.round(ratio * 100)}% of the threshold`}
      >
        <div
          className={`h-full rounded-full ${anomaly ? 'bg-white' : ratio > 0.8 ? 'bg-amber-500' : 'bg-emerald-500'}`}
          style={{ width: `${Math.min(100, ratio * 100)}%` }}
        />
      </div>
      <div className={`mt-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-xs ${muted}`}>
        <p>Reconstruction error is at {Math.round(ratio * 100)}% of the threshold (an anomaly is above 100%).</p>
        <p className="font-mono">
          error {score.reconstructionError.toFixed(4)} / threshold {score.threshold.toFixed(4)}
        </p>
      </div>
    </div>
  );
}

function ServerDetailContent() {
  const params = useParams();
  const serverId = params.id as string;
  const [data, setData] = useState<ServerDetail | null>(null);
  const [error, setError] = useState('');
  const [anomalyScore, setAnomalyScore] = useState<AnomalyScore | null>(null);

  const loadAnomalyScore = useCallback(() => {
    apiClient
      .get<AnomalyScore>(`/servers/${serverId}/anomaly-score`)
      .then(setAnomalyScore)
      .catch(() => setAnomalyScore(null));
  }, [serverId]);

  const loadData = useCallback(() => {
    apiClient
      .get<ServerDetail>(`/servers/${serverId}/metrics?limit=50`)
      .then(setData)
      .catch((err) => setError(err.message));
  }, [serverId]);

  useEffect(() => {
    loadData();
    loadAnomalyScore();

    const interval = setInterval(() => {
      loadData();
      loadAnomalyScore();
    }, 10000);

    return () => clearInterval(interval);
  }, [loadData, loadAnomalyScore]);

  const backLink = (
    <Link
      href="/servers"
      className="mb-4 inline-flex items-center gap-1 rounded-full border border-slate-200 bg-white px-3 py-1 text-sm font-medium text-slate-600 transition-colors hover:border-slate-300 hover:text-slate-900"
    >
      <ArrowLeft className="size-4" aria-hidden />
      Servers
    </Link>
  );

  if (error) {
    return (
      <div className="p-6 lg:p-10">
        <div className="mx-auto max-w-6xl">
          {backLink}
          <p className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700">{error}</p>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="p-6 lg:p-10" role="status" aria-label="Loading">
        <div className="mx-auto max-w-6xl space-y-4">
          <Skeleton className="h-7 w-24 rounded-full" />
          <Skeleton className="h-10 w-72" />
          <Skeleton className="h-36 rounded-2xl" />
          <Skeleton className="h-80 rounded-2xl" />
        </div>
      </div>
    );
  }

  // Metrics arrive oldest first, so the last one is the latest reading.
  const latest = data.metrics[data.metrics.length - 1];

  const chartData = data.metrics.map((m) => ({
    time: new Date(m.timestamp).toLocaleTimeString(),
    CPU: m.cpuUsage,
    Memory: m.memUsage,
    Disk: m.diskUsage,
    NetworkIn: m.networkIn,
    NetworkOut: m.networkOut,
    DiskRead: m.diskReadRate,
    DiskWrite: m.diskWriteRate,
    Processes: m.processCount,
    LoadAvg: m.loadAverage,
  }));

  return (
    <div className="p-6 lg:p-10">
      <div className="mx-auto max-w-6xl">
        {backLink}
        <PageHeader
          eyebrow="Server"
          title="Metrics for"
          accent={data.server.name}
          description="Live readings from this server's monitoring agent, refreshed every 10 seconds."
          actions={
            <>
              <ServerStatusBadge status={data.server.status} />
              <span
                className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-600"
                title={data.server.lastHeartbeat ? dateTime(data.server.lastHeartbeat) : undefined}
              >
                Last heartbeat <span className="font-mono">{timeAgo(data.server.lastHeartbeat)}</span>
              </span>
            </>
          }
        />

        <div className="mb-6">
          <LstmPanel score={anomalyScore} />
        </div>

        {data.metrics.length === 0 ? (
          <Card>
            <EmptyState
              icon={Activity}
              title="No metrics yet"
              hint="Make sure the agent is running and pushing with this server's API key."
            />
          </Card>
        ) : (
          <div className="space-y-6">
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <LatestTile label="CPU" value={`${latest.cpuUsage.toFixed(1)}%`} icon={Cpu} />
              <LatestTile label="Memory" value={`${latest.memUsage.toFixed(1)}%`} icon={MemoryStick} />
              <LatestTile label="Disk" value={`${latest.diskUsage.toFixed(1)}%`} icon={HardDrive} />
              <LatestTile
                label="Load average"
                value={latest.loadAverage !== null ? latest.loadAverage.toFixed(2) : '–'}
                icon={Gauge}
              />
            </div>

            <ChartCard title="Resource usage" subtitle={`Last ${data.metrics.length} readings, in percent`}>
              <ResponsiveContainer width="100%" height={300}>
                <LineChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--color-slate-200)" vertical={false} />
                  <XAxis dataKey="time" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: 'var(--color-slate-300)' }} minTickGap={24} />
                  <YAxis domain={[0, 100]} tick={AXIS_TICK} tickLine={false} axisLine={false} unit="%" />
                  <Tooltip contentStyle={TOOLTIP_STYLE} />
                  <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} formatter={legendLabel} />
                  <Line type="monotone" dataKey="CPU" stroke={COLORS.ink} strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="Memory" stroke={COLORS.grey} strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="Disk" stroke={COLORS.sand} strokeWidth={2} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </ChartCard>

            <ChartCard title="Network throughput" subtitle="Bytes per second in and out">
              <ResponsiveContainer width="100%" height={250}>
                <LineChart data={chartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--color-slate-200)" vertical={false} />
                  <XAxis dataKey="time" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: 'var(--color-slate-300)' }} minTickGap={24} />
                  <YAxis tick={AXIS_TICK} tickLine={false} axisLine={false} tickFormatter={rate} width={72} />
                  <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => rate(Number(v))} />
                  <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} formatter={legendLabel} />
                  <Line type="monotone" dataKey="NetworkIn" name="Network in" stroke={COLORS.ink} strokeWidth={2} dot={false} connectNulls />
                  <Line type="monotone" dataKey="NetworkOut" name="Network out" stroke={COLORS.grey} strokeWidth={2} dot={false} connectNulls />
                </LineChart>
              </ResponsiveContainer>
            </ChartCard>

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <ChartCard title="Disk I/O" subtitle="Bytes per second read and written">
                <ResponsiveContainer width="100%" height={220}>
                  <LineChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--color-slate-200)" vertical={false} />
                    <XAxis dataKey="time" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: 'var(--color-slate-300)' }} minTickGap={24} />
                    <YAxis tick={AXIS_TICK} tickLine={false} axisLine={false} tickFormatter={rate} width={72} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} formatter={(v) => rate(Number(v))} />
                    <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} formatter={legendLabel} />
                    <Line type="monotone" dataKey="DiskRead" name="Disk read" stroke={COLORS.ink} strokeWidth={2} dot={false} connectNulls />
                    <Line type="monotone" dataKey="DiskWrite" name="Disk write" stroke={COLORS.grey} strokeWidth={2} dot={false} connectNulls />
                  </LineChart>
                </ResponsiveContainer>
              </ChartCard>
              <ChartCard title="Processes and load" subtitle="Process count (left axis) and load average (right axis)">
                <ResponsiveContainer width="100%" height={220}>
                  <LineChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--color-slate-200)" vertical={false} />
                    <XAxis dataKey="time" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: 'var(--color-slate-300)' }} minTickGap={24} />
                    {/* Load average (about 0-10) gets its own axis; on the process-count scale (hundreds) it was a flat line at zero. */}
                    <YAxis yAxisId="processes" tick={AXIS_TICK} tickLine={false} axisLine={false} />
                    <YAxis yAxisId="load" orientation="right" tick={AXIS_TICK} tickLine={false} axisLine={false} width={40} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} formatter={legendLabel} />
                    <Line yAxisId="processes" type="monotone" dataKey="Processes" stroke={COLORS.ink} strokeWidth={2} dot={false} connectNulls />
                    <Line yAxisId="load" type="monotone" dataKey="LoadAvg" name="Load average" stroke={COLORS.grey} strokeWidth={2} dot={false} connectNulls />
                  </LineChart>
                </ResponsiveContainer>
              </ChartCard>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default function ServerDetailPage() {
  return (
    <ProtectedRoute>
      <ServerDetailContent />
    </ProtectedRoute>
  );
}
