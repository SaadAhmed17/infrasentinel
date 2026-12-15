import Link from 'next/link';
import { Activity, BrainCircuit, MessageSquareText } from 'lucide-react';
import { Logo } from '@/components/app-shell';
import { ThemeToggle } from '@/components/theme-toggle';
import { FIELD, LABEL } from '@/components/ui/styles';

const POINTS = [
  { icon: Activity, text: 'Live metrics from a lightweight agent on every server' },
  { icon: BrainCircuit, text: 'SIEM-style rules and an LSTM autoencoder flag problems early' },
  { icon: MessageSquareText, text: 'An AI assistant answers questions about your incident history' },
];

/**
 * Sign-in pages: a brand panel on the left (large screens only) and the form card on the right.
 * `accent` is an optional last word of the title, shown in the italic serif.
 */
export function AuthLayout({
  title,
  accent,
  subtitle,
  children,
  footer,
}: {
  title: string;
  accent?: string;
  subtitle?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
}) {
  return (
    <div className="flex min-h-screen bg-slate-50">
      {/* Follows the theme: a warm sand panel with a faint grid. */}
      <aside className="relative hidden w-[44%] max-w-xl grid-rows-[auto_1fr_auto] overflow-hidden border-r border-slate-200 bg-slate-100 p-10 lg:grid">
        <div className="hero-grid pointer-events-none absolute inset-0" aria-hidden />

        <Link href="/" className="relative w-fit">
          <Logo />
        </Link>

        <div className="relative self-center">
          <h2 className="text-5xl leading-[0.98] font-semibold tracking-[-0.045em] text-slate-900">
            Know before
            <br />
            it <em className="accent-serif">breaks.</em>
          </h2>
          <ul className="mt-8 space-y-4">
            {POINTS.map(({ icon: Icon, text }) => (
              <li key={text} className="flex items-start gap-3 text-sm text-slate-600">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-slate-900 text-indigo-400">
                  <Icon className="size-4" aria-hidden />
                </span>
                <span className="pt-2">{text}</span>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative text-xs text-slate-500">Final Year Project · Air University Islamabad</p>
      </aside>

      <main className="relative flex flex-1 items-center justify-center p-6">
        <ThemeToggle className="absolute top-4 right-4" />
        <div className="w-full max-w-sm">
          <Link href="/" className="mb-8 inline-block lg:hidden">
            <Logo />
          </Link>
          <h1 className="text-3xl font-semibold tracking-[-0.03em] text-slate-900">
            {title}
            {accent && (
              <>
                {' '}
                <em className="accent-serif">{accent}</em>
              </>
            )}
          </h1>
          {subtitle && <p className="mt-2 text-sm text-slate-500">{subtitle}</p>}
          <div className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">{children}</div>
          {footer && <p className="mt-6 text-center text-sm text-slate-600">{footer}</p>}
        </div>
      </main>
    </div>
  );
}

/** Shared input and button styles for the sign-in forms (fields reuse the app-wide Ledger styles). */
export const AUTH_LABEL = LABEL;
export const AUTH_INPUT = FIELD;
export const AUTH_BUTTON =
  'w-full rounded-full bg-indigo-600 py-2.5 text-sm font-medium text-white shadow-sm transition-colors hover:bg-indigo-700 disabled:opacity-50';
export const AUTH_ERROR = 'rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-700';
