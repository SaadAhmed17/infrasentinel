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
import { ThemeToggle } from '@/components/theme-toggle';
import { NotificationBell } from '@/components/notification-bell';

const LINKS: { href: string; label: string; icon: LucideIcon }[] = [
  { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { href: '/servers', label: 'Servers', icon: Server },
  { href: '/incidents', label: 'Incidents', icon: Siren },
  { href: '/rules', label: 'Rules', icon: ShieldCheck },
  { href: '/assistant', label: 'AI Assistant', icon: Bot },
  { href: '/settings', label: 'Settings', icon: Settings },
];

// Pages that never get the sidebar: public pages and the sign-in flow.
const PUBLIC_PATHS = [
  '/',
  '/about',
  '/contact',
  '/login',
  '/signup',
  '/accept-invite',
  '/check-email',
  '/verify-email',
  '/forgot-password',
  '/reset-password',
];

function isActive(pathname: string, href: string) {
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** "SECURITY_ANALYST" -> "Security analyst" */
export function roleLabel(role: string) {
  const words = role.toLowerCase().split('_');
  return [words[0].charAt(0).toUpperCase() + words[0].slice(1), ...words.slice(1)].join(' ');
}

export function Logo() {
  return (
    <span className="flex items-center gap-2.5">
      <span className="flex size-9 items-center justify-center rounded-xl bg-slate-900 shadow-sm">
        <Radar className="size-5 text-indigo-400" aria-hidden />
      </span>
      <span className="leading-tight">
        <span className="block text-base font-semibold text-slate-900">InfraSentinel</span>
        <span className="block text-[11px] text-slate-500">Operational intelligence</span>
      </span>
    </span>
  );
}

function Sidebar({
  pathname,
  open,
  overlay,
  onHide,
  onNavigate,
}: {
  pathname: string;
  open: boolean;
  overlay: boolean; // small screens: the sidebar slides in over the page, with a backdrop
  onHide: () => void;
  onNavigate: () => void;
}) {
  return (
    <>
      {overlay && (
        <div
          onClick={onHide}
          className={`fixed inset-0 z-30 bg-slate-900/30 backdrop-blur-[2px] transition-opacity duration-200 ${open ? 'opacity-100' : 'pointer-events-none opacity-0'}`}
          aria-hidden
        />
      )}
      {/* Follows the theme like the top bar: white in light, the dark card colour in dark. */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-slate-200 bg-white transition-transform duration-200 ${
          open ? 'translate-x-0' : '-translate-x-full'
        } ${overlay ? 'shadow-2xl shadow-slate-900/10' : ''}`}
        aria-hidden={!open}
      >
        <div className="flex h-16 items-center justify-between px-5">
          <Link href="/dashboard" onClick={onNavigate}>
            <Logo />
          </Link>
          <button
            onClick={onHide}
            className="rounded-full p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700"
            aria-label="Hide sidebar"
          >
            <X className="size-5" />
          </button>
        </div>

        <nav className="mt-6 flex-1 space-y-1 overflow-y-auto px-3">
          <p className="mb-3 flex items-center gap-2 px-3.5 text-xs font-medium text-slate-500">
            <span className="size-1.5 rounded-full bg-indigo-600" aria-hidden />
            Workspace
          </p>
          {LINKS.map(({ href, label, icon: Icon }) => {
            const active = isActive(pathname, href);
            return (
              <Link
                key={href}
                href={href}
                onClick={onNavigate}
                aria-current={active ? 'page' : undefined}
                className={`group relative flex items-center gap-3 rounded-full px-3.5 py-2.5 text-sm font-medium tracking-[-0.01em] transition-colors ${
                  active ? 'bg-slate-900 text-slate-50 shadow-sm' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                <Icon
                  className={`size-[18px] transition-colors ${active ? 'text-indigo-400' : 'text-slate-400 group-hover:text-slate-600'}`}
                  aria-hidden
                />
                {label}
                {active && <span className="ml-auto size-1.5 rounded-full bg-indigo-400" aria-hidden />}
              </Link>
            );
          })}
        </nav>

        <div className="m-3 rounded-2xl border border-slate-200 bg-slate-50 px-4 py-3.5">
          <p className="text-sm font-semibold tracking-[-0.01em] text-slate-900">
            Final Year <em className="accent-serif">Project</em>
          </p>
          <p className="mt-0.5 text-xs text-slate-500">Air University Islamabad</p>
        </div>
      </aside>
    </>
  );
}

const DESKTOP_QUERY = '(min-width: 1024px)'; // Tailwind's lg breakpoint
const SIDEBAR_KEY = 'sidebarOpen'; // remembers the desktop choice between visits

function isDesktopNow() {
  return typeof window !== 'undefined' && window.matchMedia(DESKTOP_QUERY).matches;
}

/** Horizontal page links, shown in the top bar while the sidebar is hidden. */
function TopNav({ pathname }: { pathname: string }) {
  return (
    <nav className="order-last -mx-1 flex w-full gap-1 overflow-x-auto pb-2 lg:order-none lg:mx-0 lg:w-auto lg:pb-0">
      {LINKS.map(({ href, label, icon: Icon }) => {
        const active = isActive(pathname, href);
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? 'page' : undefined}
            className={`flex shrink-0 items-center gap-1.5 rounded-full px-3.5 py-1.5 text-sm font-medium tracking-[-0.01em] transition-colors ${
              active ? 'bg-slate-900 text-slate-50' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
            }`}
          >
            <Icon className={`size-4 ${active ? 'text-indigo-400' : 'text-slate-400'}`} aria-hidden />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

/**
 * Layout for signed-in pages: a sidebar and a slim top bar with the alert bell, the theme
 * switch, the user's email, role and Log out. The ☰ button shows or hides the sidebar; while it is hidden, the top bar shows the
 * page links instead. On small screens the sidebar slides in over the page.
 * Public pages and signed-out visitors get the page alone.
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const pathname = usePathname();
  // These read the browser on the first client render. The shell only appears once a user is
  // signed in (client-side), so the server-rendered markup never depends on them.
  const [isDesktop, setIsDesktop] = useState(isDesktopNow);
  const [desktopOpen, setDesktopOpen] = useState(
    () => typeof window === 'undefined' || localStorage.getItem(SIDEBAR_KEY) !== 'false',
  );
  const [mobileOpen, setMobileOpen] = useState(false);

  useEffect(() => {
    const media = window.matchMedia(DESKTOP_QUERY);
    const onChange = () => {
      setIsDesktop(media.matches);
      setMobileOpen(false);
    };
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  }, []);

  const sidebarOpen = isDesktop ? desktopOpen : mobileOpen;

  function setSidebarOpen(open: boolean) {
    if (isDesktop) {
      setDesktopOpen(open);
      localStorage.setItem(SIDEBAR_KEY, String(open));
    } else {
      setMobileOpen(open);
    }
  }

  useEffect(() => {
    if (!mobileOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setMobileOpen(false);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [mobileOpen]);

  const current = LINKS.find((l) => isActive(pathname, l.href));

  // No sidebar for public pages, nor for an address with no page: the 404 page has its own header.
  if (!user || PUBLIC_PATHS.includes(pathname) || !current) return <>{children}</>;

  return (
    <div className="min-h-screen bg-slate-50">
      <Sidebar
        pathname={pathname}
        open={sidebarOpen}
        overlay={!isDesktop}
        onHide={() => setSidebarOpen(false)}
        onNavigate={() => setMobileOpen(false)}
      />

      {/* full-height column: the top bar stays put and only <main> scrolls, whatever the bar's height */}
      <div className={`flex h-dvh flex-col transition-[padding] duration-200 ${isDesktop && desktopOpen ? 'pl-64' : ''}`}>
        <header className="z-20 flex min-h-14 shrink-0 flex-wrap items-center justify-between gap-x-4 border-b border-slate-200/80 bg-slate-50/80 px-4 backdrop-blur-md lg:px-8">
          <div className="flex h-14 items-center gap-3">
            <button
              onClick={() => setSidebarOpen(!sidebarOpen)}
              className="rounded-full p-2 text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900"
              aria-label={sidebarOpen ? 'Hide sidebar' : 'Show sidebar'}
              aria-expanded={sidebarOpen}
            >
              <Menu className="size-5" />
            </button>
            {sidebarOpen ? (
              <span className="flex items-center gap-2 text-sm font-medium text-slate-600">
                <span className="size-1.5 rounded-full bg-indigo-600" aria-hidden />
                {current?.label}
              </span>
            ) : (
              <Link href="/dashboard" className="hidden sm:block">
                <Logo />
              </Link>
            )}
          </div>

          {!sidebarOpen && <TopNav pathname={pathname} />}

          <div className="flex h-14 items-center gap-3">
            <div className="flex items-center gap-0.5">
              <NotificationBell />
              <ThemeToggle />
            </div>
            <span className="h-6 w-px bg-slate-200" aria-hidden />
            <span className="flex items-center gap-2.5">
              <span
                className="flex size-8 items-center justify-center rounded-full bg-slate-900 text-sm font-semibold text-indigo-400"
                aria-hidden
              >
                {user.email.charAt(0).toUpperCase()}
              </span>
              <span className={`hidden leading-tight ${sidebarOpen ? 'sm:block' : 'xl:block'}`}>
                <span className="block max-w-48 truncate text-sm font-medium text-slate-900">{user.email}</span>
                <span className="block text-xs text-slate-500">{roleLabel(user.role)}</span>
              </span>
              {/* role pill only while the name block above is hidden */}
              <span
                className={`rounded-full border border-slate-200 px-2.5 py-0.5 text-xs font-medium text-slate-600 ${
                  sidebarOpen ? 'hidden' : 'hidden sm:inline xl:hidden'
                }`}
              >
                {roleLabel(user.role)}
              </span>
            </span>
            <button
              onClick={logout}
              className="flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3.5 py-1.5 text-sm font-medium text-slate-600 transition-colors hover:border-slate-300 hover:text-slate-900"
            >
              <LogOut className="size-4" aria-hidden />
              <span className="hidden sm:inline">Log out</span>
            </button>
          </div>
        </header>

        <main className="min-h-0 flex-1 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}
