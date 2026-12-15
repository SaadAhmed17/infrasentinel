'use client';

import { useEffect, useState } from 'react';
import { apiClient } from '@/lib/api-client';

/**
 * "Resend verification email" for an address. The API sends at most one link a minute per
 * account, so the button waits 60 seconds after each send (and after signup, which just sent one).
 */
export function ResendVerification({ email, startWithCooldown = false }: { email: string; startWithCooldown?: boolean }) {
  const [cooldown, setCooldown] = useState(startWithCooldown ? 60 : 0);
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState('');
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = setTimeout(() => setCooldown((s) => s - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  async function resend() {
    setSending(true);
    setMessage('');
    setFailed(false);
    try {
      const res = await apiClient.post<{ message: string }>('/auth/resend-verification', { email });
      setMessage(res.message);
      setCooldown(60);
    } catch (err) {
      setFailed(true);
      setMessage(err instanceof Error ? err.message : 'Could not send the email. Please try again.');
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="space-y-2">
      <button
        type="button"
        onClick={resend}
        disabled={sending || cooldown > 0}
        className="w-full rounded-full border border-slate-300 bg-white py-2.5 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50"
      >
        {sending ? 'Sending...' : cooldown > 0 ? `Resend verification email (${cooldown}s)` : 'Resend verification email'}
      </button>
      {message && (
        <p className={`text-center text-xs ${failed ? 'text-red-600' : 'text-slate-500'}`} role="status">
          {message}
        </p>
      )}
    </div>
  );
}
