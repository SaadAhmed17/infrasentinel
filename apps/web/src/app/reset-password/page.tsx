'use client';

import { Suspense, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { LinkIcon } from 'lucide-react';
import { apiClient } from '@/lib/api-client';
import { AUTH_BUTTON, AUTH_ERROR, AUTH_INPUT, AUTH_LABEL, AuthLayout } from '@/components/auth-layout';

/** Opened from the password reset email. */
function ResetPassword() {
  const token = useSearchParams().get('token');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    if (newPassword !== confirmPassword) {
      setError('The two passwords do not match.');
      return;
    }
    setLoading(true);
    try {
      await apiClient.post('/auth/reset-password', { token, newPassword });
      // The reset signed out every session, this browser's included: start fresh on the sign-in page.
      localStorage.removeItem('accessToken');
      localStorage.removeItem('refreshToken');
      window.location.assign('/login?reset=1');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not reset your password. Please try again.');
      setLoading(false);
    }
  }

  if (!token) {
    return (
      <AuthLayout title="Reset link incomplete">
        <div className="flex flex-col items-center text-center">
          <span className="mb-3 flex size-12 items-center justify-center rounded-full bg-red-50 text-red-600">
            <LinkIcon className="size-6" aria-hidden />
          </span>
          <p className="text-sm text-slate-700">This link is missing its token. Please check the link you were sent.</p>
          <Link href="/forgot-password" className="mt-4 text-sm font-medium text-indigo-600 hover:text-indigo-700">
            Request a new link
          </Link>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Choose a new" accent="password" subtitle="Every device signed in to your account will be signed out.">
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className={AUTH_LABEL}>New password</label>
          <input
            type="password"
            required
            minLength={8}
            autoComplete="new-password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            className={AUTH_INPUT}
          />
          <p className="mt-1 text-xs text-slate-500">At least 8 characters.</p>
        </div>
        <div>
          <label className={AUTH_LABEL}>Confirm new password</label>
          <input
            type="password"
            required
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            className={AUTH_INPUT}
          />
        </div>
        {error && (
          <div className={AUTH_ERROR}>
            {error}
            {/expired|invalid/i.test(error) && (
              <>
                {' '}
                <Link href="/forgot-password" className="font-medium underline">
                  Request a new link
                </Link>
              </>
            )}
          </div>
        )}
        <button type="submit" disabled={loading} className={AUTH_BUTTON}>
          {loading ? 'Saving...' : 'Set new password'}
        </button>
      </form>
    </AuthLayout>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={null}>
      <ResetPassword />
    </Suspense>
  );
}
