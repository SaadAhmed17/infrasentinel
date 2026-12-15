'use client';

import { Suspense, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Loader2, MailWarning } from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';
import { AuthLayout } from '@/components/auth-layout';

/** Opened from the verification email: confirms the address, then opens the dashboard. */
function VerifyEmail() {
  const token = useSearchParams().get('token');
  const { verifyEmail } = useAuth();
  const [error, setError] = useState(token ? '' : 'This verification link is missing its token. Please check the link you were sent.');
  // Each link works once, so make sure it is sent only once (React runs effects twice in development).
  const started = useRef(false);

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    verifyEmail(token).catch((err: unknown) => {
      setError(err instanceof Error ? err.message : 'Could not verify your email address.');
    });
  }, [token, verifyEmail]);

  if (error) {
    return (
      <AuthLayout title="Link not valid">
        <div className="flex flex-col items-center text-center">
          <span className="mb-3 flex size-12 items-center justify-center rounded-full bg-red-50 text-red-600">
            <MailWarning className="size-6" aria-hidden />
          </span>
          <p className="text-sm text-slate-700">{error}</p>
          <p className="mt-2 text-xs text-slate-500">
            Sign in with your email and password to get a new verification link. If your address is already
            verified, you can simply sign in.
          </p>
          <Link href="/login" className="mt-4 text-sm font-medium text-indigo-600 hover:text-indigo-700">
            Go to sign in
          </Link>
        </div>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout title="Verifying your" accent="email">
      <div className="flex items-center justify-center gap-2 text-sm text-slate-600" role="status">
        <Loader2 className="size-4 animate-spin" aria-hidden />
        Confirming your address and signing you in...
      </div>
    </AuthLayout>
  );
}

export default function VerifyEmailPage() {
  return (
    <Suspense fallback={null}>
      <VerifyEmail />
    </Suspense>
  );
}
