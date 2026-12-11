// Turns an alert's raw `details` JSON (written by the API's rule engine) into one plain
// sentence for the Incidents page. Each rule type stores different fields; anything
// unexpected falls back to "key: value" pairs so no information is hidden.

type Details = Record<string, unknown>;

const METRIC_LABELS: Record<string, { label: string; unit: string }> = {
  CPU_USAGE: { label: 'CPU usage', unit: '%' },
  MEM_USAGE: { label: 'Memory usage', unit: '%' },
  DISK_USAGE: { label: 'Disk usage', unit: '%' },
  NETWORK_IN: { label: 'Network in', unit: ' B/s' },
  NETWORK_OUT: { label: 'Network out', unit: ' B/s' },
  DISK_READ_RATE: { label: 'Disk read rate', unit: ' B/s' },
  DISK_WRITE_RATE: { label: 'Disk write rate', unit: ' B/s' },
  PROCESS_COUNT: { label: 'Process count', unit: '' },
  LOAD_AVERAGE: { label: 'Load average', unit: '' },
};

// Bookkeeping fields used by auto-resolve, shown separately (or not at all).
const INTERNAL_FIELDS = new Set(['lastSeenAt', 'autoResolvedAt']);

function num(v: unknown, digits = 1): string {
  return typeof v === 'number' ? Number(v.toFixed(digits)).toString() : String(v);
}

function bytesPerSecond(v: unknown): string {
  if (typeof v !== 'number') return String(v);
  if (v >= 1024 * 1024) return `${num(v / (1024 * 1024))} MB/s`;
  if (v >= 1024) return `${num(v / 1024)} KB/s`;
  return `${num(v)} B/s`;
}

function duration(seconds: unknown): string {
  if (typeof seconds !== 'number') return String(seconds);
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days} d ${hours} h`;
  if (hours > 0) return `${hours} h ${minutes} min`;
  return minutes > 0 ? `${minutes} min` : `${seconds} s`;
}

function fallback(d: Details): string {
  return Object.entries(d)
    .filter(([k]) => !INTERNAL_FIELDS.has(k))
    .map(([k, v]) => `${k}: ${typeof v === 'object' ? JSON.stringify(v) : String(v)}`)
    .join(', ');
}

export function describeAlert(ruleType: string, details: unknown): string {
  const d: Details = details && typeof details === 'object' && !Array.isArray(details) ? (details as Details) : {};
  switch (ruleType) {
    case 'METRIC_THRESHOLD': {
      const m = METRIC_LABELS[String(d.metricField)];
      if (!m || d.value === undefined) break;
      // details do not store the operator (greater or less than), so the wording stays neutral
      const show = (v: unknown) => (m.unit === ' B/s' ? bytesPerSecond(v) : `${num(v)}${m.unit}`);
      return `${m.label} ${show(d.value)} (rule threshold ${show(d.threshold)})`;
    }
    case 'ANOMALY_DETECTION':
      if (d.reconstructionError === undefined) break;
      return `LSTM reconstruction error ${num(d.reconstructionError, 4)}, above the threshold of ${num(d.threshold, 4)}`;
    case 'HEARTBEAT_MISSING':
      if (d.lastHeartbeat === undefined) break;
      return `No heartbeat for ${duration(d.secondsSinceLastHeartbeat)} (last heartbeat ${new Date(String(d.lastHeartbeat)).toLocaleString()})`;
    case 'EVENT_FREQUENCY':
      if (d.count === undefined) break;
      return `${d.count} ${String(d.eventType)} events from ${String(d.groupByField)} ${String(d.groupValue)}`;
    case 'CREDENTIAL_STUFFING':
      if (d.email === undefined) break;
      return `${num(d.totalFailures, 0)} failed logins for ${String(d.email)} from ${num(d.distinctIpCount, 0)} different IPs, followed by a successful login`;
    case 'UNUSUAL_ACCESS':
      if (d.username === undefined) break;
      return `sudo by ${String(d.username)} (${d.reason === 'unapproved_user' ? 'user not on the approved list' : 'outside business hours'})${d.command ? `: ${String(d.command)}` : ''}`;
  }
  return fallback(d);
}

/** When auto-resolve closed this alert, or null if it did not. */
export function autoResolvedAt(details: unknown): Date | null {
  const raw = details && typeof details === 'object' ? (details as Details).autoResolvedAt : undefined;
  return typeof raw === 'string' ? new Date(raw) : null;
}
