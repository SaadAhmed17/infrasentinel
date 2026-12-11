'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  Bot,
  LayoutDashboard,
  LogOut,
  Menu,
  Radar,
  Server,
  Settings,
  ShieldCheck,
  Siren,
  X,
  type LucideIcon,
} from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';

const LINKS: { href: string; label: string; icon: LucideIcon }[] = [
  { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/servers', label: 'Servers', icon: Server },
  { href: '/incidents', label: 'Incidents', icon: Siren },
  { href: '/rules', label: 'Rules', icon: ShieldCheck },
  { href: '/assistant', label: 'AI Assistant', icon: Bot },
  { href: '/settings', label: 'Settings', icon: Settings },
];

// Pages that never get the sidebar: public pages and the sign-in flow.
const PUBLIC_PATHS = ['/', '/about', '/contact', '/login', '/signup', '/accept-invite'];

function isActive(pathname: string, href: string) {
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** "SECURITY_ANALYST" -> "Security analyst" */
function roleLabel(role: string) {
  const words = role.toLowerCase().split('_');
  return [words[0].charAt(0).toUpperCase() + words[0].slice(1), ...words.slice(1)].join(' ');
}

export function Logo({ light = false }: { light?: boolean }) {
  return (
    <span className="flex items-center gap-2.5">
      <span className="flex size-9 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-cyan-400 shadow-sm">
        <Radar className="size-5 text-white" aria-hidden />
      </span>
      <span className="leading-tight">
        <span className={`block text-base font-semibold ${light ? 'text-white' : 'text-slate-900'}`}>InfraSentinel</span>
        <span className={`block text-[11px] ${light ? 'text-slate-400' : 'text-slate-500'}`}>Operational intelligence</span>
      </span>
    </span>
  );
}

function Sidebar({ pathname, open, onClose }: { pathname: string; open: boolean; onClose: () => void }) {
  return (
    <>
      {/* backdrop on small screens */}
      <div
        onClick={onClose}
        className={`fixed inset-0 z-30 bg-slate-900/50 transition-opacity lg:hidden ${open ? 'opacity-100' : 'pointer-events-none opacity-0'}`}
        aria-hidden
      />
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col bg-slate-900 transition-transform lg:translate-x-0 ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex h-16 items-center justify-between px-5">
          <Link href="/dashboard" onClick={onClose}>
            <Logo light />
          </Link>
          <button onClick={onClose} className="rounded-md p-1 text-slate-400 hover:text-white lg:hidden" aria-label="Close menu">
            <X className="size-5" />
          </button>
        </div>

        <nav className="mt-4 flex-1 space-y-1 px-3">
          {LINKS.map(({ href, label, icon: Icon }) => {
            const active = isActive(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                onClick={onClose}
                className={`relative flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
                  active ? 'bg-indigo-500/15 text-white' : 'text-slate-400 hover:bg-white/5 hover:text-slate-100'
                }`}
              >
                {active && <span className="absolute inset-y-2 left-0 w-1 rounded-r bg-cyan-400" aria-hidden />}
                <Icon className={`size-5 ${active ? 'text-cyan-300' : ''}`} aria-hidden />
                {label}
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-white/10 px-5 py-4 text-[11px] leading-relaxed text-slate-500">
          Final Year Project
          <br />
          Air University Islamabad
        </div>
      </aside>
    </>
  );
}

/**
 * Layout for signed-in pages: a sidebar (a slide-in menu on small screens) and a slim top bar
 * with the user's email, role and Log out. Public pages and signed-out visitors get the page alone.
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const pathname = usePathname();
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setMenuOpen(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [menuOpen]);

  if (!user || PUBLIC_PATHS.includes(pathname)) return <>{children}</>;

  const current = LINKS.find((l) => isActive(pathname, l.href));

  return (
    <div className="min-h-screen bg-slate-50">
      <Sidebar pathname={pathname} open={menuOpen} onClose={() => setMenuOpen(false)} />

      <div className="lg:pl-64">
        <header className="sticky top-0 z-20 flex h-14 items-center justify-between gap-4 border-b border-slate-200 bg-white/90 px-4 backdrop-blur lg:px-8">
          <div className="flex items-center gap-3">
            <button
              onClick={() => setMenuOpen(true)}
              className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100 lg:hidden"
              aria-label="Open menu"
            >
              <Menu className="size-5" />
            </button>
            <span className="text-sm font-medium text-slate-500">{current?.label}</span>
          </div>

          <div className="flex items-center gap-3">
            <span className="flex size-8 items-center justify-center rounded-full bg-indigo-100 text-sm font-semibold text-indigo-700" aria-hidden>
              {user.email.charAt(0).toUpperCase()}
            </span>
            <span className="hidden text-sm text-slate-700 sm:inline">{user.email}</span>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600 ring-1 ring-slate-200">
              {roleLabel(user.role)}
            </span>
            <button
              onClick={logout}
              className="flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-50 hover:text-slate-900"
            >
              <LogOut className="size-4" aria-hidden />
              <span className="hidden sm:inline">Log out</span>
            </button>
          </div>
        </header>

        <main>{children}</main>
      </div>
    </div>
  );
}
