import Link from 'next/link';
import { ArrowLeft, LayoutDashboard } from 'lucide-react';
import { Logo } from '@/components/app-shell';
import { ThemeToggle } from '@/components/theme-toggle';

/** Shown for any address that has no page. */
export default function NotFound() {
  return (
    <div className="relative flex min-h-screen flex-col bg-slate-50">
      <div className="hero-grid pointer-events-none absolute inset-0" aria-hidden />

      <header className="relative flex items-center justify-between px-6 py-5 sm:px-10">
        <Link href="/">
          <Logo />
        </Link>
        <ThemeToggle />
      </header>

      <main className="relative flex flex-1 items-center justify-center px-6 pb-20">
        <div className="max-w-xl text-center">
          <p className="inline-flex items-center gap-2 text-sm font-medium text-slate-600">
            <span className="size-2 rounded-full bg-indigo-600" aria-hidden />
            Error 404
          </p>
          <h1 className="mt-4 text-5xl leading-[0.98] font-semibold tracking-[-0.045em] text-slate-900 sm:text-6xl">
            This page is <em className="accent-serif">off the map.</em>
          </h1>
          <p className="mx-auto mt-5 max-w-md text-base text-slate-500">
            The address may be mistyped, or the page may have moved. Head back to a page you know.
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <Link
              href="/dashboard"
              className="inline-flex items-center gap-2 rounded-full bg-indigo-600 px-5 py-2.5 text-sm font-medium text-white shadow-sm transition-colors hover:bg-indigo-700"
            >
              <LayoutDashboard className="size-4" aria-hidden />
              Go to the dashboard
            </Link>
            <Link
              href="/"
              className="inline-flex items-center gap-2 rounded-full border border-slate-300 bg-white px-5 py-2.5 text-sm font-medium text-slate-700 transition-colors hover:border-slate-400 hover:text-slate-900"
            >
              <ArrowLeft className="size-4" aria-hidden />
              Back to the home page
            </Link>
          </div>
        </div>
      </main>
    </div>
  );
}
