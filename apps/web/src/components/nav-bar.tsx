'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useAuth } from '@/contexts/auth-context';

const LINKS = [
  { href: '/dashboard', label: 'Dashboard' },
  { href: '/servers', label: 'Servers' },
  { href: '/incidents', label: 'Incidents' },
  { href: '/rules', label: 'Rules' },
  { href: '/assistant', label: 'Assistant' },
  { href: '/settings', label: 'Settings' },
];

/** One navigation bar for every signed-in page (hidden on login, signup and invite pages). */
export function NavBar() {
  const { user, logout } = useAuth();
  const pathname = usePathname();
  if (!user) return null;

  return (
    <nav className="border-b bg-white">
      <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-8 py-3">
        <div className="flex items-center gap-6">
          <Link href="/dashboard" className="font-semibold text-gray-900">InfraSentinel</Link>
          <div className="flex items-center gap-1">
            {LINKS.map((l) => {
              const active = pathname === l.href || pathname.startsWith(`${l.href}/`);
              return (
                <Link
                  key={l.href}
                  href={l.href}
                  className={`rounded-md px-3 py-1.5 text-sm ${
                    active ? 'bg-blue-50 font-medium text-blue-700' : 'text-gray-600 hover:bg-gray-100'
                  }`}
                >
                  {l.label}
                </Link>
              );
            })}
          </div>
        </div>
        <div className="flex items-center gap-3 text-sm text-gray-600">
          <span>{user.email} ({user.role})</span>
          <button onClick={logout} className="rounded-md border px-3 py-1.5 hover:bg-gray-100">
            Log out
          </button>
        </div>
      </div>
    </nav>
  );
}
