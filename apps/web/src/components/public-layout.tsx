'use client';

import { useState } from 'react';
import Link from 'next/link';
import { ArrowRight, LayoutDashboard, Menu, X } from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';
import { Logo } from '@/components/app-shell';
import { ThemeToggle } from '@/components/theme-toggle';
import { PROJECT } from '@/lib/site-content';

// Sections of the home page. "/#about" also works from the About and Contact pages: it opens
// the home page and scrolls to the section.
const SECTION_LINKS = [
  { href: '/#features', label: 'Features' },
  { href: '/#how-it-works', label: 'How it works' },
  { href: '/#evaluation', label: 'Evaluation' },
  { href: '/#about', label: 'About' },
  { href: '/#contact', label: 'Contact' },
];

/**
 * Sign-in buttons for visitors; "Open dashboard" for someone already signed in.
 * tone="dark" is for dark backgrounds (the hero and the closing banner).
 */
export function AuthActions({ size = 'sm', tone = 'light' }: { size?: 'sm' | 'lg'; tone?: 'light' | 'dark' }) {
  const { user, loading } = useAuth();
  const pad = size === 'lg' ? 'px-5 py-3 text-base' : 'px-4 py-2 text-sm';
  const primary = `inline-flex items-center gap-2 rounded-lg bg-indigo-600 font-medium text-white shadow-sm transition-colors hover:bg-indigo-500 ${pad}`;
  const secondary =
    tone === 'dark'
      ? `inline-flex items-center rounded-lg border border-white/20 bg-white/5 font-medium text-white backdrop-blur transition-colors hover:bg-white/10 ${pad}`
      : `inline-flex items-center rounded-lg border border-slate-300 bg-white font-medium text-slate-700 transition-colors hover:bg-slate-50 ${pad}`;

  // Until the saved session is read, keep the space without showing the wrong buttons.
  if (loading) return <span className={`inline-block ${size === 'lg' ? 'h-12 w-48' : 'h-9 w-40'}`} aria-hidden />;

  if (user) {
    return (
      <Link href="/dashboard" className={primary}>
        <LayoutDashboard className="size-4" aria-hidden />
        Open dashboard
      </Link>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-3">
      <Link href="/signup" className={primary}>
        Get started
        <ArrowRight className="size-4" aria-hidden />
      </Link>
      <Link href="/login" className={secondary}>
        Sign in
      </Link>
    </div>
  );
}

function PublicHeader() {
  const [open, setOpen] = useState(false);

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/70 bg-background/80 backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between gap-6 px-6">
        <Link href="/" onClick={() => setOpen(false)}>
          <Logo />
        </Link>

        <nav className="hidden items-center gap-1 lg:flex">
          {SECTION_LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className="rounded-lg px-3 py-2 text-sm font-medium text-slate-600 transition-colors hover:text-slate-900"
            >
              {l.label}
            </Link>
          ))}
        </nav>

        <div className="hidden items-center gap-2 lg:flex">
          <ThemeToggle />
          <AuthActions />
        </div>

        <div className="flex items-center gap-1 lg:hidden">
          <ThemeToggle />
          <button
            onClick={() => setOpen(!open)}
            className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100"
            aria-label={open ? 'Close menu' : 'Open menu'}
            aria-expanded={open}
          >
            {open ? <X className="size-5" /> : <Menu className="size-5" />}
          </button>
        </div>
      </div>

      {open && (
        <div className="space-y-1 border-t border-slate-200 bg-background px-6 py-4 lg:hidden">
          {SECTION_LINKS.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              onClick={() => setOpen(false)}
              className="block rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100"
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

const FOOTER_COLUMNS = [
  {
    title: 'Product',
    links: [
      { href: '/#features', label: 'Features' },
      { href: '/#how-it-works', label: 'How it works' },
      { href: '/#preview', label: 'Preview' },
      { href: '/#evaluation', label: 'Evaluation' },
    ],
  },
  {
    title: 'Project',
    links: [
      { href: '/about', label: 'About the project' },
      { href: '/contact', label: 'Contact' },
    ],
  },
  {
    title: 'Account',
    links: [
      { href: '/signup', label: 'Create an organization' },
      { href: '/login', label: 'Sign in' },
    ],
  },
];

function PublicFooter() {
  return (
    <footer className="border-t border-slate-200 bg-white">
      <div className="mx-auto grid max-w-6xl gap-10 px-6 py-12 md:grid-cols-[1.4fr_repeat(3,1fr)]">
        <div>
          <Logo />
          <p className="mt-4 max-w-xs text-sm leading-relaxed text-slate-500">
            AI-augmented operational intelligence for teams that run many servers.
          </p>
        </div>
        {FOOTER_COLUMNS.map((col) => (
          <div key={col.title}>
            <p className="text-xs font-semibold tracking-wider text-slate-900 uppercase">{col.title}</p>
            <ul className="mt-4 space-y-2.5 text-sm">
              {col.links.map((l) => (
                <li key={l.href}>
                  <Link href={l.href} className="text-slate-600 transition-colors hover:text-indigo-600">
                    {l.label}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div className="border-t border-slate-100">
        <p className="mx-auto max-w-6xl px-6 py-5 text-xs text-slate-500">
          Final Year Project · {PROJECT.degree} · {PROJECT.department}, {PROJECT.university}
        </p>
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
