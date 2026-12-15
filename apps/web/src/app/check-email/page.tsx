'use client';

import { Suspense } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { MailCheck } from 'lucide-react';
import { AuthLayout } from '@/components/auth-layout';
import { ResendVerification } from '@/components/resend-verification';

/** Shown after signup when email verification is switched on. */
function CheckEmail() {
  const email = useSearchParams().get('email') ?? '';

  return (
    <AuthLayout
      title="Check your"
      accent="inbox"
      subtitle="One more step before you can sign in."
      footer={
        <Link href="/login" className="font-medium text-indigo-600 hover:text-indigo-700">
          Back to sign in
        </Link>
      }
    >
      <div className="flex flex-col items-center text-center">
        <span className="mb-3 flex size-12 items-center justify-center rounded-full bg-slate-900 text-indigo-400">
          <MailCheck className="size-6" aria-hidden />
        </span>
        <p className="text-sm text-slate-700">
          We sent a verification link to{' '}
          {email ? <span className="font-medium text-slate-900">{email}</span> : 'your email address'}. Open it to
          confirm your address and sign in. The link is valid for 24 hours.
        </p>
        <p className="mt-2 text-xs text-slate-500">Nothing there? Check your spam folder.</p>
      </div>
      {email && (
        <div className="mt-5">
          <ResendVerification email={email} startWithCooldown />
        </div>
      )}
    </AuthLayout>
  );
}

export default function CheckEmailPage() {
  return (
    <Suspense fallback={null}>
      <CheckEmail />
    </Suspense>
  );
}
