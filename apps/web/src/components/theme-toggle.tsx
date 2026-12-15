'use client';

import { useSyncExternalStore } from 'react';
import { Moon, Sun } from 'lucide-react';

// The theme is the "dark" class on <html>: layout.tsx sets it before the first paint from
// localStorage, and this switch changes it. Light is the default.
const THEME_KEY = 'theme';

function subscribe(onChange: () => void) {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
  return () => observer.disconnect();
}

function isDarkNow() {
  return document.documentElement.classList.contains('dark');
}

/** Sun/moon button that switches between the light and dark theme and remembers the choice. */
export function ThemeToggle({ className = '' }: { className?: string }) {
  // The server cannot know the saved theme, so it renders the light icon; the browser then
  // switches to the real one without a hydration error.
  const dark = useSyncExternalStore(subscribe, isDarkNow, () => false);

  function toggle() {
    const next = !dark;
    document.documentElement.classList.toggle('dark', next);
    try {
      localStorage.setItem(THEME_KEY, next ? 'dark' : 'light');
    } catch {
      // storage blocked: the theme still changes for this page
    }
  }

  return (
    <button
      type="button"
      onClick={toggle}
      className={`rounded-full p-2 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 focus-visible:ring-2 focus-visible:ring-indigo-500/30 focus-visible:outline-none ${className}`}
      aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
      title={dark ? 'Light theme' : 'Dark theme'}
    >
      {dark ? <Sun className="size-5" aria-hidden /> : <Moon className="size-5" aria-hidden />}
    </button>
  );
}
