'use client';

import { Suspense, useState } from 'react';
import Link from 'next/link';
import { useSearchParams, useRouter } from 'next/navigation';
import { LinkIcon } from 'lucide-react';
import { apiClient } from '@/lib/api-client';
import { AUTH_BUTTON, AUTH_ERROR, AUTH_INPUT, AUTH_LABEL, AuthLayout } from '@/components/auth-layout';

function AcceptInviteForm() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const token = searchParams.get('token');

  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');

    if (!token) {
      setError('Invalid invitation link — no token found.');
      return;
    }

    setLoading(true);

    try {
      const data = await apiClient.post<{
        accessToken: string;
        refreshToken: string;
      }>('/auth/accept-invitation', {
        token,
        password,
      });

      localStorage.setItem('accessToken', data.accessToken);
      localStorage.setItem('refreshToken', data.refreshToken);

      router.push('/dashboard');
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Failed to accept invitation',
      );
    } finally {
      setLoading(false);
    }
  }

  if (!token) {
    return (
      <AuthLayout title="Invitation link incomplete">
        <div className="flex flex-col items-center text-center">
          <span className="mb-3 flex size-12 items-center justify-center rounded-full bg-red-50 text-red-600">
            <LinkIcon className="size-6" aria-hidden />
          </span>
          <p className="text-sm text-slate-700">
            This invitation link is missing a token. Please check the link you were sent.
          </p>
          <Link href="/login" className="mt-4 text-sm font-medium text-indigo-600 hover:text-indigo-700">
            Go to sign in
          </Link>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Join your team on InfraSentinel" subtitle="Set a password to accept this invitation.">
      <form onSubmit={handleSubmit} className="space-y-4">
        <div>
          <label className={AUTH_LABEL}>Password</label>
          <input
            type="password"
            required
            minLength={8}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={AUTH_INPUT}
          />
          <p className="mt-1 text-xs text-slate-500">At least 8 characters.</p>
        </div>

        {error && <p className={AUTH_ERROR}>{error}</p>}

        <button type="submit" disabled={loading} className={AUTH_BUTTON}>
          {loading ? 'Joining...' : 'Accept & Join'}
        </button>
      </form>
    </AuthLayout>
  );
}

export default function AcceptInvitePage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">
          Loading...
        </div>
      }
    >
      <AcceptInviteForm />
    </Suspense>
  );
}
