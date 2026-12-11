'use client';

import { useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { ArrowRight, LayoutDashboard, Menu, X } from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';
import { Logo } from '@/components/app-shell';

const PUBLIC_LINKS = [
  { href: '/', label: 'Home' },
  { href: '/about', label: 'About' },
  { href: '/contact', label: 'Contact' },
];

/** Sign-in buttons for visitors; "Open dashboard" for someone already signed in. */
export function AuthActions({ size = 'sm' }: { size?: 'sm' | 'lg' }) {
  const { user, loading } = useAuth();
  const pad = size === 'lg' ? 'px-5 py-3 text-base' : 'px-4 py-2 text-sm';

  // Until the saved session is read, keep the space without showing the wrong buttons.
  if (loading) return <span className={`inline-block ${size === 'lg' ? 'h-12 w-48' : 'h-9 w-40'}`} aria-hidden />;

  if (user) {
    return (
      <Link
        href="/dashboard"
        className={`inline-flex items-center gap-2 rounded-lg bg-indigo-600 font-medium text-white shadow-sm hover:bg-indigo-700 ${pad}`}
      >
        <LayoutDashboard className="size-4" aria-hidden />
        Open dashboard
      </Link>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Link
        href="/signup"
        className={`inline-flex items-center gap-2 rounded-lg bg-indigo-600 font-medium text-white shadow-sm hover:bg-indigo-700 ${pad}`}
      >
        Get started
        <ArrowRight className="size-4" aria-hidden />
      </Link>
      <Link
        href="/login"
        className={`inline-flex items-center rounded-lg border border-slate-300 bg-white font-medium text-slate-700 hover:bg-slate-50 ${pad}`}
      >
        Sign in
      </Link>
    </div>
  );
}

function PublicHeader() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/70 bg-white/80 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-6 px-6">
        <Link href="/" onClick={() => setOpen(false)}>
          <Logo />
        </Link>

        <nav className="hidden items-center gap-1 md:flex">
          {PUBLIC_LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className={`rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                pathname === l.href ? 'text-indigo-700' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {l.label}
            </Link>
          ))}
        </nav>

        <div className="hidden md:block">
          <AuthActions />
        </div>

        <button
          onClick={() => setOpen(!open)}
          className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100 md:hidden"
          aria-label={open ? 'Close menu' : 'Open menu'}
          aria-expanded={open}
        >
          {open ? <X className="size-5" /> : <Menu className="size-5" />}
        </button>
      </div>

      {open && (
        <div className="space-y-1 border-t border-slate-200 bg-white px-6 py-4 md:hidden">
          {PUBLIC_LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              onClick={() => setOpen(false)}
              className={`block rounded-lg px-3 py-2 text-sm font-medium ${
                pathname === l.href ? 'bg-indigo-50 text-indigo-700' : 'text-slate-700 hover:bg-slate-50'
              }`}
            >
              {l.label}
            </Link>
          ))}
          <div className="pt-3">
            <AuthActions />
          </div>
        </div>
      )}
    </header>
  );
}

function PublicFooter() {
  return (
    <footer className="border-t border-slate-200 bg-white">
      <div className="mx-auto flex max-w-6xl flex-col gap-6 px-6 py-10 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <Logo />
          <p className="mt-3 text-sm text-slate-500">
            Final Year Project · BS Computer Science
            <br />
            Department of Computer Science, Air University Islamabad
          </p>
        </div>
        <nav className="flex gap-6 text-sm text-slate-600">
          {PUBLIC_LINKS.map((l) => (
            <Link key={l.href} href={l.href} className="hover:text-indigo-600">
              {l.label}
            </Link>
          ))}
          <Link href="/login" className="hover:text-indigo-600">
            Sign in
          </Link>
        </nav>
      </div>
    </footer>
  );
}

/** Layout for the public pages (home, about, contact): header, page content, footer. */
export function PublicLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col bg-white">
      <PublicHeader />
      <main className="flex-1">{children}</main>
      <PublicFooter />
    </div>
  );
}
