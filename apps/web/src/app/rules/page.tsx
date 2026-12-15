'use client';

import { useEffect, useState } from 'react';
import {
  Activity,
  BrainCircuit,
  Gauge,
  HeartPulse,
  Pencil,
  Plus,
  Repeat,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Users,
  type LucideIcon,
} from 'lucide-react';
import { ProtectedRoute } from '@/components/protected-route';
import { apiClient } from '@/lib/api-client';
import { SeverityBadge } from '@/components/ui/badges';
import { Card, EmptyState, PageHeader, SkeletonRows } from '@/components/ui/states';
import { FIELD, LABEL, TABLE, TD, TH, THEAD_ROW, TR } from '@/components/ui/styles';

interface Rule {
  id: string;
  name: string;
  ruleType: string;
  metricField: string | null;
  operator: string | null;
  threshold: number | null;
  durationSeconds: number;
  eventType: string | null;
  groupByField: string | null;
  maxCount: number | null;
  windowSeconds: number | null;
  severity: string;
  isActive: boolean;
  approvedUsernames: string | null;
  businessHourStartUTC: number | null;
  businessHourEndUTC: number | null;
}

const RULE_TYPES = [
  { value: 'METRIC_THRESHOLD', label: 'Metric Threshold (e.g. high CPU)' },
  { value: 'EVENT_FREQUENCY', label: 'Event Frequency (e.g. brute-force login)' },
  { value: 'HEARTBEAT_MISSING', label: 'Heartbeat Missing (e.g. service crash)' },
  { value: 'CREDENTIAL_STUFFING', label: 'Credential Stuffing (multi-IP failures then success)' },
  { value: 'ANOMALY_DETECTION', label: 'AI Anomaly Detection (LSTM-Autoencoder)' },
  { value: 'UNUSUAL_ACCESS', label: 'Unauthorized Root Access (sudo, unknown user or off-hours)' },
];

// One icon per rule type, shown next to the rule name.
const RULE_ICONS: Record<string, LucideIcon> = {
  METRIC_THRESHOLD: Gauge,
  EVENT_FREQUENCY: Repeat,
  HEARTBEAT_MISSING: HeartPulse,
  CREDENTIAL_STUFFING: Users,
  ANOMALY_DETECTION: BrainCircuit,
  UNUSUAL_ACCESS: ShieldAlert,
};

const METRIC_FIELDS = [
  { value: 'CPU_USAGE', label: 'CPU Usage (%)' },
  { value: 'MEM_USAGE', label: 'Memory Usage (%)' },
  { value: 'DISK_USAGE', label: 'Disk Usage (%)' },
  { value: 'NETWORK_IN', label: 'Network In (bytes/sec)' },
  { value: 'NETWORK_OUT', label: 'Network Out (bytes/sec)' },
  { value: 'DISK_READ_RATE', label: 'Disk Read Rate (bytes/sec)' },
  { value: 'DISK_WRITE_RATE', label: 'Disk Write Rate (bytes/sec)' },
  { value: 'PROCESS_COUNT', label: 'Process Count' },
  { value: 'LOAD_AVERAGE', label: 'Load Average' },
];

const NOTE = 'rounded-xl border border-indigo-200 bg-indigo-50/60 px-4 py-3 text-xs leading-relaxed text-slate-700';
const ROW_BUTTON = 'inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs font-medium transition-colors';

function describeCondition(r: Rule) {
  switch (r.ruleType) {
    case 'METRIC_THRESHOLD':
      return `${r.metricField} ${r.operator === 'GREATER_THAN' ? '>' : '<'} ${r.threshold}, sustained ${r.durationSeconds}s`;
    case 'EVENT_FREQUENCY':
      return `${r.maxCount}+ ${r.eventType} per ${r.groupByField} in ${r.windowSeconds}s`;
    case 'HEARTBEAT_MISSING':
      return `No heartbeat for ${r.durationSeconds}s`;
    case 'CREDENTIAL_STUFFING':
      return `${r.maxCount}+ distinct IPs failing then succeeding, within ${r.windowSeconds}s`;
    case 'ANOMALY_DETECTION':
      return 'LSTM reconstruction error exceeds per-server threshold';
    case 'UNUSUAL_ACCESS':
      return `sudo by unapproved user, or outside business hours`;
    default:
      return '—';
  }
}

function RulesContent() {
  const [rules, setRules] = useState<Rule[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [ruleType, setRuleType] = useState('METRIC_THRESHOLD');
  const [name, setName] = useState('');
  const [metricField, setMetricField] = useState('CPU_USAGE');
  const [operator, setOperator] = useState('GREATER_THAN');
  const [threshold, setThreshold] = useState('80');
  const [durationSeconds, setDurationSeconds] = useState('60');
  const [eventType, setEventType] = useState('AUTH_LOGIN_FAILURE');
  const [groupByField, setGroupByField] = useState('ipAddress');
  const [maxCount, setMaxCount] = useState('5');
  const [windowSeconds, setWindowSeconds] = useState('600');
  const [severity, setSeverity] = useState('MEDIUM');
  const [saving, setSaving] = useState(false);
  const [approvedUsernames, setApprovedUsernames] = useState('saad');
  const [businessHourStartUTC, setBusinessHourStartUTC] = useState('9');
  const [businessHourEndUTC, setBusinessHourEndUTC] = useState('18');

  function loadRules() {
    apiClient
      .get<Rule[]>('/rules')
      .then(setRules)
      .catch((err) => setError(err.message))
      .finally(() => setLoaded(true));
  }
  const PRESETS = [
    { label: 'SSH Brute-Force', ruleType: 'EVENT_FREQUENCY', eventType: 'SSH_LOGIN_FAILURE', groupByField: 'ipAddress', maxCount: '5', windowSeconds: '60', severity: 'CRITICAL' },
    { label: 'Web Login Brute-Force', ruleType: 'EVENT_FREQUENCY', eventType: 'AUTH_LOGIN_FAILURE', groupByField: 'ipAddress', maxCount: '10', windowSeconds: '300', severity: 'HIGH' },
    { label: 'High CPU', ruleType: 'METRIC_THRESHOLD', metricField: 'CPU_USAGE', operator: 'GREATER_THAN', threshold: '85', durationSeconds: '60', severity: 'HIGH' },
    { label: 'Service Crash', ruleType: 'HEARTBEAT_MISSING', durationSeconds: '30', severity: 'CRITICAL' },
    { label: 'Unauthorized Root Access', ruleType: 'UNUSUAL_ACCESS', severity: 'HIGH' },
  ];

  useEffect(() => {
    loadRules();
  }, []);

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError('');
    try {
      let payload: Record<string, unknown> = { name, ruleType, severity };

      if (ruleType === 'METRIC_THRESHOLD') {
        payload = { ...payload, metricField, operator, threshold: Number(threshold), durationSeconds: Number(durationSeconds) };
      } else if (ruleType === 'EVENT_FREQUENCY') {
        payload = { ...payload, eventType, groupByField, maxCount: Number(maxCount), windowSeconds: Number(windowSeconds) };
      } else if (ruleType === 'HEARTBEAT_MISSING') {
        payload = { ...payload, durationSeconds: Number(durationSeconds) };
      } else if (ruleType === 'CREDENTIAL_STUFFING') {
        payload = { ...payload, windowSeconds: Number(windowSeconds), maxCount: Number(maxCount) };
      } else if (ruleType === 'UNUSUAL_ACCESS') {
        payload = {
          ...payload,
          approvedUsernames,
          businessHourStartUTC: businessHourStartUTC ? Number(businessHourStartUTC) : null,
          businessHourEndUTC: businessHourEndUTC ? Number(businessHourEndUTC) : null,
        };
      }

      if (editingRuleId) {
        await apiClient.patch(`/rules/${editingRuleId}`, payload);
      } else {
        await apiClient.post('/rules', payload);
      }
      resetForm();
      loadRules();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save rule');
    } finally {
      setSaving(false);
    }
  }

  async function handleToggle(rule: Rule) {
    await apiClient.patch(`/rules/${rule.id}/toggle`, { isActive: !rule.isActive });
    loadRules();
  }

  async function handleDelete(rule: Rule) {
    if (confirm(`Delete rule "${rule.name}"? This also removes its alert history.`)) {
      await apiClient.delete(`/rules/${rule.id}`);
      loadRules();
    }
  }

  const [editingRuleId, setEditingRuleId] = useState<string | null>(null);

  function startEdit(r: Rule) {
    setEditingRuleId(r.id);
    setName(r.name);
    setRuleType(r.ruleType);
    setMetricField(r.metricField ?? 'CPU_USAGE');
    setOperator(r.operator ?? 'GREATER_THAN');
    setThreshold(String(r.threshold ?? '80'));
    setDurationSeconds(String(r.durationSeconds ?? '60'));
    setEventType(r.eventType ?? 'AUTH_LOGIN_FAILURE');
    setGroupByField(r.groupByField ?? 'ipAddress');
    setMaxCount(String(r.maxCount ?? '5'));
    setWindowSeconds(String(r.windowSeconds ?? '600'));
    setSeverity(r.severity);
    setShowForm(true);
    setApprovedUsernames(r.approvedUsernames ?? 'saad');
    setBusinessHourStartUTC(String(r.businessHourStartUTC ?? '9'));
    setBusinessHourEndUTC(String(r.businessHourEndUTC ?? '18'));
  }

  function resetForm() {
    setEditingRuleId(null);
    setName('');
    setShowForm(false);
  }

  function applyPreset(p: (typeof PRESETS)[number]) {
    setName(p.label);
    setRuleType(p.ruleType);
    if (p.metricField) setMetricField(p.metricField);
    if (p.operator) setOperator(p.operator);
    if (p.threshold) setThreshold(p.threshold);
    if (p.durationSeconds) setDurationSeconds(p.durationSeconds);
    if (p.eventType) setEventType(p.eventType);
    if (p.groupByField) setGroupByField(p.groupByField);
    if (p.maxCount) setMaxCount(p.maxCount);
    if (p.windowSeconds) setWindowSeconds(p.windowSeconds);
    setSeverity(p.severity);
  }

  const activeCount = rules.filter((r) => r.isActive).length;

  return (
    <div className="p-6 lg:p-10">
      <div className="mx-auto max-w-6xl">
        <PageHeader
          eyebrow="Rules"
          title="Detection"
          accent="rules."
          description={
            loaded
              ? `${activeCount} of ${rules.length} rules active. SIEM-style rules and the LSTM model are checked every evaluation cycle.`
              : 'SIEM-style rules and the LSTM model are checked every evaluation cycle.'
          }
          actions={
            <button
              onClick={() => { if (editingRuleId) resetForm(); else setShowForm(!showForm); }}
              aria-expanded={showForm}
              className="inline-flex items-center gap-1.5 rounded-full bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition-colors hover:bg-indigo-700"
            >
              <Plus className="size-4" aria-hidden />
              New rule
            </button>
          }
        />

        {error && !showForm && (
          <p className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700">{error}</p>
        )}

        {showForm && (
          <Card className="mb-6 overflow-hidden">
            <div className="border-b border-slate-100 px-6 py-5">
              <h2 className="text-lg font-semibold tracking-[-0.02em] text-slate-900">
                {editingRuleId ? 'Edit' : 'New'} <em className="accent-serif">rule</em>
              </h2>
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <span className="flex items-center gap-1 text-xs font-medium text-slate-500">
                  <Sparkles className="size-3.5" aria-hidden />
                  Quick presets:
                </span>
                {PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => applyPreset(p)}
                    className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-slate-700 transition-colors hover:border-indigo-300 hover:text-indigo-700"
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            <form onSubmit={handleCreate} className="space-y-5 px-6 py-5">
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div>
                  <label className={LABEL}>Rule name</label>
                  <input value={name} onChange={(e) => setName(e.target.value)} required className={FIELD} />
                </div>
                <div>
                  <label className={LABEL}>Rule type</label>
                  <select value={ruleType} onChange={(e) => setRuleType(e.target.value)} className={FIELD}>
                    {RULE_TYPES.map((t) => (
                      <option key={t.value} value={t.value}>{t.label}</option>
                    ))}
                  </select>
                </div>
              </div>

              {ruleType === 'METRIC_THRESHOLD' && (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  <div>
                    <label className={LABEL}>Metric</label>
                    <select value={metricField} onChange={(e) => setMetricField(e.target.value)} className={FIELD}>
                      {METRIC_FIELDS.map((m) => (
                        <option key={m.value} value={m.value}>{m.label}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className={LABEL}>Operator</label>
                    <select value={operator} onChange={(e) => setOperator(e.target.value)} className={FIELD}>
                      <option value="GREATER_THAN">Greater than</option>
                      <option value="LESS_THAN">Less than</option>
                    </select>
                  </div>
                  <div>
                    <label className={LABEL}>Threshold</label>
                    <input type="number" value={threshold} onChange={(e) => setThreshold(e.target.value)} className={FIELD} />
                  </div>
                  <div>
                    <label className={LABEL}>Sustained for (seconds)</label>
                    <input type="number" value={durationSeconds} onChange={(e) => setDurationSeconds(e.target.value)} className={FIELD} />
                  </div>
                </div>
              )}

              {ruleType === 'EVENT_FREQUENCY' && (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
                  <div>
                    <label className={LABEL}>Event type</label>
                    <input value={eventType} onChange={(e) => setEventType(e.target.value)} className={FIELD} />
                  </div>
                  <div>
                    <label className={LABEL}>Group by field</label>
                    <input value={groupByField} onChange={(e) => setGroupByField(e.target.value)} className={FIELD} />
                  </div>
                  <div>
                    <label className={LABEL}>Max count</label>
                    <input type="number" value={maxCount} onChange={(e) => setMaxCount(e.target.value)} className={FIELD} />
                  </div>
                  <div>
                    <label className={LABEL}>Window (seconds)</label>
                    <input type="number" value={windowSeconds} onChange={(e) => setWindowSeconds(e.target.value)} className={FIELD} />
                  </div>
                </div>
              )}

              {ruleType === 'HEARTBEAT_MISSING' && (
                <div className="max-w-xs">
                  <label className={LABEL}>Missing for at least (seconds)</label>
                  <input type="number" value={durationSeconds} onChange={(e) => setDurationSeconds(e.target.value)} className={FIELD} />
                </div>
              )}

              {ruleType === 'CREDENTIAL_STUFFING' && (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label className={LABEL}>Min distinct IPs</label>
                    <input type="number" value={maxCount} onChange={(e) => setMaxCount(e.target.value)} className={FIELD} />
                  </div>
                  <div>
                    <label className={LABEL}>Window (seconds)</label>
                    <input type="number" value={windowSeconds} onChange={(e) => setWindowSeconds(e.target.value)} className={FIELD} />
                  </div>
                </div>
              )}

              {ruleType === 'ANOMALY_DETECTION' && (
                <p className={NOTE}>
                  No extra configuration needed — this rule checks every server against its own trained LSTM-Autoencoder model on each evaluation cycle.
                </p>
              )}

              {ruleType === 'UNUSUAL_ACCESS' && (
                <div className="space-y-4">
                  <div>
                    <label className={LABEL}>Approved usernames (comma-separated)</label>
                    <input
                      value={approvedUsernames}
                      onChange={(e) => setApprovedUsernames(e.target.value)}
                      placeholder="saad, hashim"
                      className={FIELD}
                    />
                    <p className="mt-1 text-xs text-slate-500">
                      Leave blank to skip the unapproved-user check and only flag off-hours access.
                    </p>
                  </div>
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    <div>
                      <label className={LABEL}>Business hours start (UTC)</label>
                      <input
                        type="number"
                        min="0"
                        max="23"
                        value={businessHourStartUTC}
                        onChange={(e) => setBusinessHourStartUTC(e.target.value)}
                        className={FIELD}
                      />
                    </div>
                    <div>
                      <label className={LABEL}>Business hours end (UTC)</label>
                      <input
                        type="number"
                        min="0"
                        max="23"
                        value={businessHourEndUTC}
                        onChange={(e) => setBusinessHourEndUTC(e.target.value)}
                        className={FIELD}
                      />
                    </div>
                  </div>
                  <p className={NOTE}>
                    Watches real <code>sudo</code> commands shipped from your VMs&apos; auth logs. Flags any command run by a user not on the approved list, or run outside the configured business-hour window (UTC).
                  </p>
                </div>
              )}

              <div className="max-w-xs">
                <label className={LABEL}>Severity</label>
                <select value={severity} onChange={(e) => setSeverity(e.target.value)} className={FIELD}>
                  <option value="LOW">Low</option>
                  <option value="MEDIUM">Medium</option>
                  <option value="HIGH">High</option>
                  <option value="CRITICAL">Critical</option>
                </select>
              </div>

              {error && <p className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700">{error}</p>}
              <div className="flex gap-2 border-t border-slate-100 pt-4">
                <button
                  type="submit"
                  disabled={saving}
                  className="rounded-full bg-indigo-600 px-5 py-2 text-sm font-medium text-white shadow-sm transition-colors hover:bg-indigo-700 disabled:opacity-50"
                >
                  {saving ? 'Saving...' : editingRuleId ? 'Update rule' : 'Create rule'}
                </button>
                <button
                  type="button"
                  onClick={resetForm}
                  className="rounded-full border border-slate-200 px-5 py-2 text-sm font-medium text-slate-700 transition-colors hover:border-slate-300 hover:bg-slate-50"
                >
                  Cancel
                </button>
              </div>
            </form>
          </Card>
        )}

        <Card className="overflow-hidden">
          {!loaded ? (
            <SkeletonRows rows={5} />
          ) : rules.length === 0 ? (
            <EmptyState icon={ShieldCheck} title="No rules yet" hint="Click New rule and pick a quick preset to get started." />
          ) : (
            <div className="overflow-x-auto">
              <table className={TABLE}>
                <thead>
                  <tr className={THEAD_ROW}>
                    <th className={TH}>Rule</th>
                    <th className={TH}>Condition</th>
                    <th className={TH}>Severity</th>
                    <th className={TH}>Active</th>
                    <th className={`${TH} text-right`}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {rules.map((r) => {
                    const Icon = RULE_ICONS[r.ruleType] ?? Activity;
                    return (
                      <tr key={r.id} className={`${TR} ${r.isActive ? '' : 'text-slate-400'}`}>
                        <td className={TD}>
                          <div className="flex items-center gap-3">
                            <span
                              className={`flex size-9 shrink-0 items-center justify-center rounded-full ${
                                r.isActive ? 'bg-slate-900 text-indigo-400' : 'bg-slate-100 text-slate-400'
                              }`}
                            >
                              <Icon className="size-4" aria-hidden />
                            </span>
                            <div>
                              <p className={`font-medium tracking-[-0.01em] ${r.isActive ? 'text-slate-900' : 'text-slate-500'}`}>{r.name}</p>
                              <p className="text-xs text-slate-500">
                                {RULE_TYPES.find((t) => t.value === r.ruleType)?.label.split(' (')[0] ?? r.ruleType}
                              </p>
                            </div>
                          </div>
                        </td>
                        <td className={`${TD} font-mono text-xs text-slate-600`}>{describeCondition(r)}</td>
                        <td className={TD}>
                          <SeverityBadge severity={r.severity} />
                        </td>
                        <td className={TD}>
                          <button
                            onClick={() => handleToggle(r)}
                            role="switch"
                            aria-checked={r.isActive}
                            title={r.isActive ? 'Active: click to turn off' : 'Inactive: click to turn on'}
                            className="flex items-center gap-2"
                          >
                            <span
                              className={`relative inline-flex h-5 w-9 shrink-0 rounded-full transition-colors ${
                                r.isActive ? 'bg-indigo-600' : 'bg-slate-300'
                              }`}
                            >
                              <span
                                className={`absolute top-0.5 size-4 rounded-full bg-white shadow transition-transform ${
                                  r.isActive ? 'translate-x-4' : 'translate-x-0.5'
                                }`}
                              />
                            </span>
                            <span className={`text-xs font-medium ${r.isActive ? 'text-slate-900' : 'text-slate-500'}`}>
                              {r.isActive ? 'Active' : 'Inactive'}
                            </span>
                          </button>
                        </td>
                        <td className={TD}>
                          <div className="flex items-center justify-end gap-2">
                            <button
                              onClick={() => startEdit(r)}
                              className={`${ROW_BUTTON} border-slate-200 text-slate-700 hover:border-slate-300 hover:bg-slate-100`}
                            >
                              <Pencil className="size-3" aria-hidden />
                              Edit
                            </button>
                            <button
                              onClick={() => handleDelete(r)}
                              className={`${ROW_BUTTON} border-red-200 text-red-700 hover:bg-red-50`}
                            >
                              <Trash2 className="size-3" aria-hidden />
                              Delete
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}

export default function RulesPage() {
  return (
    <ProtectedRoute>
      <RulesContent />
    </ProtectedRoute>
  );
}
