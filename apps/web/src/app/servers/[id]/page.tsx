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
import { Card, EmptyState, Skeleton } from '@/components/ui/states';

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
  borderRadius: 8,
  borderColor: 'var(--color-slate-200)',
  backgroundColor: 'var(--card)',
  fontSize: 12,
};

/** Bytes per second in a short readable form, for the network and disk axes. */
function rate(bytes: number) {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB/s`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB/s`;
  return `${Math.round(bytes)} B/s`;
}

function ChartCard({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <Card className="p-5">
      <div className="mb-4">
        <h2 className="text-base font-semibold text-slate-900">{title}</h2>
        {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
      </div>
      {children}
    </Card>
  );
}

function LatestTile({ label, value, icon: Icon }: { label: string; value: string; icon: LucideIcon }) {
  return (
    <Card className="flex items-center gap-3 p-4">
      <span className="flex size-9 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
        <Icon className="size-4" aria-hidden />
      </span>
      <div>
        <p className="text-xs text-slate-500">{label}</p>
        <p className="text-lg font-semibold tabular-nums text-slate-900">{value}</p>
      </div>
    </Card>
  );
}

function LstmPanel({ score }: { score: AnomalyScore | null }) {
  if (!score || score.error || score.reconstructionError === undefined || !score.threshold) {
    return (
      <Card className="flex items-center gap-3 p-4 text-sm text-slate-500">
        <BrainCircuit className="size-5 text-slate-400" aria-hidden />
        LSTM anomaly score is not available for this server right now.
      </Card>
    );
  }
  const ratio = score.reconstructionError / score.threshold;
  const anomaly = !!score.isAnomaly;
  return (
    <Card className={`p-4 ${anomaly ? 'border-indigo-200 bg-indigo-50/40' : ''}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <span className={`flex size-9 items-center justify-center rounded-lg ${anomaly ? 'bg-indigo-100 text-indigo-600' : 'bg-emerald-50 text-emerald-600'}`}>
            <BrainCircuit className="size-5" aria-hidden />
          </span>
          <div>
            <p className="text-xs text-slate-500">LSTM anomaly detection</p>
            <p className={`font-semibold ${anomaly ? 'text-indigo-700' : 'text-emerald-700'}`}>
              {anomaly ? 'Anomaly detected' : 'Normal behaviour'}
            </p>
          </div>
        </div>
        <p className="font-mono text-xs text-slate-500">
          error {score.reconstructionError.toFixed(4)} / threshold {score.threshold.toFixed(4)}
        </p>
      </div>
      <div className="mt-3 h-2 overflow-hidden rounded-full bg-slate-100" title={`${Math.round(ratio * 100)}% of the threshold`}>
        <div
          className={`h-full rounded-full ${anomaly ? 'bg-indigo-600' : ratio > 0.8 ? 'bg-amber-500' : 'bg-emerald-500'}`}
          style={{ width: `${Math.min(100, ratio * 100)}%` }}
        />
      </div>
      <p className="mt-1 text-xs text-slate-500">
        Reconstruction error is at {Math.round(ratio * 100)}% of the threshold (an anomaly is above 100%).
      </p>
    </Card>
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
    <Link href="/servers" className="inline-flex items-center gap-1 text-sm font-medium text-slate-500 hover:text-indigo-600">
      <ArrowLeft className="size-4" aria-hidden />
      Servers
    </Link>
  );

  if (error) {
    return (
      <div className="p-6 lg:p-8">
        <div className="mx-auto max-w-5xl">
          {backLink}
          <p className="mt-4 rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">{error}</p>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="p-6 lg:p-8" role="status" aria-label="Loading">
        <div className="mx-auto max-w-5xl space-y-4">
          <Skeleton className="h-5 w-24" />
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-20 rounded-xl" />
          <Skeleton className="h-80 rounded-xl" />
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
    <div className="p-6 lg:p-8">
      <div className="mx-auto max-w-5xl">
        {backLink}
        <div className="mt-2 mb-6 flex flex-wrap items-center gap-3">
          <h1 className="text-3xl font-semibold tracking-[-0.03em] text-slate-900">{data.server.name}</h1>
          <ServerStatusBadge status={data.server.status} />
          <span className="text-sm text-slate-500" title={data.server.lastHeartbeat ? dateTime(data.server.lastHeartbeat) : undefined}>
            Last heartbeat {timeAgo(data.server.lastHeartbeat)}
          </span>
        </div>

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
                  <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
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
                  <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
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
                    <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
                    <Line type="monotone" dataKey="DiskRead" name="Disk read" stroke={COLORS.ink} strokeWidth={2} dot={false} connectNulls />
                    <Line type="monotone" dataKey="DiskWrite" name="Disk write" stroke={COLORS.grey} strokeWidth={2} dot={false} connectNulls />
                  </LineChart>
                </ResponsiveContainer>
              </ChartCard>
              <ChartCard title="Processes and load" subtitle="Process count and load average">
                <ResponsiveContainer width="100%" height={220}>
                  <LineChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--color-slate-200)" vertical={false} />
                    <XAxis dataKey="time" tick={AXIS_TICK} tickLine={false} axisLine={{ stroke: 'var(--color-slate-300)' }} minTickGap={24} />
                    <YAxis tick={AXIS_TICK} tickLine={false} axisLine={false} />
                    <Tooltip contentStyle={TOOLTIP_STYLE} />
                    <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
                    <Line type="monotone" dataKey="Processes" stroke={COLORS.ink} strokeWidth={2} dot={false} connectNulls />
                    <Line type="monotone" dataKey="LoadAvg" name="Load average" stroke={COLORS.grey} strokeWidth={2} dot={false} connectNulls />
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
