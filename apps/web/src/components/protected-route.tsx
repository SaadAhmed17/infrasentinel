'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { Radar } from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';

export function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !user) {
      router.push('/login');
    }
  }, [loading, user, router]);

  if (loading) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-5 bg-slate-50" role="status" aria-live="polite">
        <span className="relative flex size-14 items-center justify-center">
          <span className="absolute inset-0 animate-ping rounded-full bg-indigo-500/15" aria-hidden />
          <span className="relative flex size-14 items-center justify-center rounded-full bg-slate-900">
            <Radar className="size-6 text-indigo-400" aria-hidden />
          </span>
        </span>
        <div className="text-center">
          <p className="text-base font-semibold tracking-[-0.02em] text-slate-900">
            Infra<em className="accent-serif">Sentinel</em>
          </p>
          <p className="mt-1 text-sm text-slate-500">Checking your session…</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return null; // briefly rendered while redirect happens
  }

  return <>{children}</>;
}