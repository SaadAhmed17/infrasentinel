'use client';

import { Suspense, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { CheckCircle2 } from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';
import { isUnverifiedEmailError, signInErrorMessage } from '@/lib/api-client';
import { AUTH_BUTTON, AUTH_ERROR, AUTH_INPUT, AUTH_LABEL, AuthLayout } from '@/components/auth-layout';
import { ResendVerification } from '@/components/resend-verification';

function LoginForm() {
  const { login } = useAuth();
  // Set by the reset-password page after a successful reset.
  const passwordWasReset = useSearchParams().get('reset') === '1';
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  // The address whose sign-in was refused because it isn't verified yet (offers a new link).
  const [unverifiedEmail, setUnverifiedEmail] = useState('');
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setUnverifiedEmail('');
    setLoading(true);
    try {
      await login(email, password);
    } catch (err) {
      setError(signInErrorMessage(err));
      if (isUnverifiedEmailError(err)) setUnverifiedEmail(email);
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthLayout
      title="Sign in to"
      accent="InfraSentinel"
      subtitle="Welcome back. Enter your details to open the dashboard."
      footer={
        <>
          No account?{' '}
          <Link href="/signup" className="font-medium text-indigo-600 hover:text-indigo-700">
            Sign up
          </Link>
        </>
      }
    >
      <form onSubmit={handleSubmit} className="space-y-4">
        {passwordWasReset && (
          <p className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2.5 text-sm text-emerald-700" role="status">
            <CheckCircle2 className="size-4 shrink-0" aria-hidden />
            Your password was changed. Sign in with your new password.
          </p>
        )}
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
        <div>
          <div className="flex items-baseline justify-between">
            <label className={AUTH_LABEL}>Password</label>
            <Link
              href={email ? `/forgot-password?email=${encodeURIComponent(email)}` : '/forgot-password'}
              className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
            >
              Forgot password?
            </Link>
          </div>
          <input
            type="password"
            required
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={AUTH_INPUT}
          />
        </div>
        {error && <p className={AUTH_ERROR}>{error}</p>}
        <button type="submit" disabled={loading} className={AUTH_BUTTON}>
          {loading ? 'Signing in...' : 'Sign in'}
        </button>
        {unverifiedEmail && <ResendVerification email={unverifiedEmail} />}
      </form>
    </AuthLayout>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginForm />
    </Suspense>
  );
}
