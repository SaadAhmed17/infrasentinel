'use client';

import { useState } from 'react';
import { CheckCircle2, KeyRound, UserCircle2 } from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';
import { roleLabel } from '@/components/app-shell';
import { ProtectedRoute } from '@/components/protected-route';
import { apiClient } from '@/lib/api-client';
import { Card, PageHeader } from '@/components/ui/states';

const FIELD =
  'mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20';
const LABEL = 'block text-sm font-medium text-slate-700';

function SectionTitle({ icon: Icon, title, hint }: { icon: typeof KeyRound; title: string; hint: string }) {
  return (
    <div className="mb-5 flex items-start gap-3">
      <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
        <Icon className="size-5" aria-hidden />
      </span>
      <div>
        <h2 className="text-base font-semibold text-slate-900">{title}</h2>
        <p className="text-sm text-slate-500">{hint}</p>
      </div>
    </div>
  );
}

/** For when the current password is forgotten: emails a reset link to the signed-in account. */
function ResetLinkOption({ email }: { email: string }) {
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState('');
  const [failed, setFailed] = useState(false);
  const [sent, setSent] = useState(false); // one link per visit: the API sends at most one a minute

  async function sendLink() {
    setSending(true);
    setMessage('');
    setFailed(false);
    try {
      await apiClient.post('/auth/forgot-password', { email });
      setMessage(`Reset link sent to ${email}. It is valid for 30 minutes.`);
      setSent(true);
    } catch (err) {
      setFailed(true);
      setMessage(err instanceof Error ? err.message : 'Could not send the reset link.');
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="mt-6 border-t border-slate-200 pt-5">
      <p className="text-sm text-slate-600">
        Forgot your current password? We can email a reset link to <span className="font-medium">{email}</span>.
      </p>
      <button
        type="button"
        onClick={sendLink}
        disabled={sending || sent}
        className="mt-3 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50 disabled:opacity-50"
      >
        {sending ? 'Sending...' : 'Email me a reset link'}
      </button>
      {message && (
        <p className={`mt-2 text-sm ${failed ? 'text-red-600' : 'text-emerald-600'}`} role="status">
          {message}
        </p>
      )}
    </div>
  );
}

function SettingsContent() {
  const { user } = useAuth();
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [success, setSuccess] = useState(false);
  const [saving, setSaving] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setSuccess(false);

    if (newPassword !== confirmPassword) {
      setError('New passwords do not match');
      return;
    }

    setSaving(true);
    try {
      // The change signs out every other session; this one keeps working with the new tokens.
      const tokens = await apiClient.post<{ accessToken: string; refreshToken: string }>(
        '/auth/change-password',
        { currentPassword, newPassword },
      );
      localStorage.setItem('accessToken', tokens.accessToken);
      localStorage.setItem('refreshToken', tokens.refreshToken);
      setSuccess(true);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to change password');
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="p-6 lg:p-8">
      <div className="mx-auto max-w-2xl">
        <PageHeader title="Settings" description="Your account and password." />

        {user && (
          <Card className="mb-6 p-6">
            <SectionTitle icon={UserCircle2} title="Account" hint="Signed in to this organization as:" />
            <dl className="grid grid-cols-1 gap-4 text-sm sm:grid-cols-2">
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Email</dt>
                <dd className="mt-1 text-slate-900">{user.email}</dd>
              </div>
              <div>
                <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">Role</dt>
                <dd className="mt-1">
                  <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700">
                    {roleLabel(user.role)}
                  </span>
                </dd>
              </div>
            </dl>
          </Card>
        )}

        <Card className="p-6">
          <SectionTitle icon={KeyRound} title="Change password" hint="Use at least 8 characters." />
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className={LABEL}>Current password</label>
              <input
                type="password"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className={FIELD}
              />
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className={LABEL}>New password</label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  className={FIELD}
                />
              </div>
              <div>
                <label className={LABEL}>Confirm new password</label>
                <input
                  type="password"
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  className={FIELD}
                />
              </div>
            </div>
            {error && <p className="rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">{error}</p>}
            {success && (
              <p className="flex items-center gap-2 rounded-lg bg-emerald-50 px-4 py-2 text-sm text-emerald-700">
                <CheckCircle2 className="size-4" aria-hidden />
                Password changed. You were signed out everywhere else.
              </p>
            )}
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
            >
              {saving ? 'Saving...' : 'Change Password'}
            </button>
          </form>
          {user && <ResetLinkOption email={user.email} />}
        </Card>
      </div>
    </div>
  );
}

export default function SettingsPage() {
  return (
    <ProtectedRoute>
      <SettingsContent />
    </ProtectedRoute>
  );
}
