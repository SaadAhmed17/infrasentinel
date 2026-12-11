import Link from 'next/link';
import { Activity, BrainCircuit, MessageSquareText } from 'lucide-react';
import { Logo } from '@/components/app-shell';
import { ThemeToggle } from '@/components/theme-toggle';

const POINTS = [
  { icon: Activity, text: 'Live metrics from a lightweight agent on every server' },
  { icon: BrainCircuit, text: 'SIEM-style rules and an LSTM autoencoder flag problems early' },
  { icon: MessageSquareText, text: 'An AI assistant answers questions about your incident history' },
];

/** Sign-in pages: a brand panel on the left (large screens only) and the form card on the right. */
export function AuthLayout({
  title,
  subtitle,
  children,
  footer,
}: {
  title: string;
  subtitle?: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
}) {
  return (
    <div className="flex min-h-screen bg-slate-50">
      <aside className="stay-dark relative hidden w-[44%] max-w-xl flex-col justify-between overflow-hidden bg-slate-900 p-10 lg:flex">
        <div className="pointer-events-none absolute -top-32 -right-32 size-96 rounded-full bg-indigo-500/25 blur-3xl" aria-hidden />
        <div className="pointer-events-none absolute -bottom-40 -left-24 size-96 rounded-full bg-cyan-400/15 blur-3xl" aria-hidden />

        <Link href="/" className="relative">
          <Logo light />
        </Link>

        <div className="relative">
          <h2 className="text-3xl font-semibold leading-tight tracking-tight text-white">
            Monitor every server.
            <br />
            <span className="bg-gradient-to-r from-indigo-300 to-cyan-300 bg-clip-text text-transparent">
              Catch incidents early.
            </span>
          </h2>
          <ul className="mt-8 space-y-4">
            {POINTS.map(({ icon: Icon, text }) => (
              <li key={text} className="flex items-start gap-3 text-sm text-slate-300">
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-white/10 text-cyan-300">
                  <Icon className="size-4" aria-hidden />
                </span>
                <span className="pt-1.5">{text}</span>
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
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{title}</h1>
          {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
          <div className="mt-6 rounded-xl border border-slate-200 bg-white p-6 shadow-sm">{children}</div>
          {footer && <p className="mt-6 text-center text-sm text-slate-600">{footer}</p>}
        </div>
      </main>
    </div>
  );
}

/** Shared input and button styles for the sign-in forms. */
export const AUTH_LABEL = 'block text-sm font-medium text-slate-700';
export const AUTH_INPUT =
  'mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20';
export const AUTH_BUTTON =
  'w-full rounded-lg bg-indigo-600 py-2.5 text-sm font-medium text-white shadow-sm transition-colors hover:bg-indigo-700 disabled:opacity-50';
export const AUTH_ERROR = 'rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700';
