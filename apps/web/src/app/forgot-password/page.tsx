'use client';

import { Suspense, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { MailCheck } from 'lucide-react';
import { apiClient } from '@/lib/api-client';
import { AUTH_BUTTON, AUTH_ERROR, AUTH_INPUT, AUTH_LABEL, AuthLayout } from '@/components/auth-layout';

function ForgotPassword() {
  // The sign-in page passes the address that was typed there, to save typing it again.
  const [email, setEmail] = useState(useSearchParams().get('email') ?? '');
  const [sentMessage, setSentMessage] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = await apiClient.post<{ message: string }>('/auth/forgot-password', { email });
      setSentMessage(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not send the reset link. Please try again.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthLayout
      title="Reset your"
      accent="password"
      subtitle="Enter your account's email and we'll send you a link to choose a new password."
      footer={
        <>
          Remembered it?{' '}
          <Link href="/login" className="font-medium text-indigo-600 hover:text-indigo-700">
            Sign in
          </Link>
        </>
      }
    >
      {sentMessage ? (
        <div className="flex flex-col items-center text-center" role="status">
          <span className="mb-3 flex size-12 items-center justify-center rounded-full bg-emerald-50 text-emerald-600">
            <MailCheck className="size-6" aria-hidden />
          </span>
          <p className="text-sm text-slate-700">{sentMessage}</p>
          <p className="mt-2 text-xs text-slate-500">
            The link is valid for 30 minutes and works once. Nothing there? Check your spam folder.
          </p>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className={AUTH_LABEL}>Email</label>
            <input
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className={AUTH_INPUT}
            />
          </div>
          {error && <p className={AUTH_ERROR}>{error}</p>}
          <button type="submit" disabled={loading} className={AUTH_BUTTON}>
            {loading ? 'Sending...' : 'Send reset link'}
          </button>
        </form>
      )}
    </AuthLayout>
  );
}

export default function ForgotPasswordPage() {
  return (
    <Suspense fallback={null}>
      <ForgotPassword />
    </Suspense>
  );
}
