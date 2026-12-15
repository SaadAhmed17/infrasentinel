import type { LucideIcon } from 'lucide-react';

/** Shown when a list has nothing in it: an icon in a round tile, a title and a hint. */
export function EmptyState({
  icon: Icon,
  title,
  hint,
  tone = 'slate',
}: {
  icon: LucideIcon;
  title: string;
  hint?: string;
  tone?: 'slate' | 'emerald';
}) {
  const circle = tone === 'emerald' ? 'bg-emerald-50 text-emerald-600' : 'bg-slate-900 text-indigo-400';
  return (
    <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
      <span className={`mb-4 flex size-12 items-center justify-center rounded-full ${circle}`}>
        <Icon className="size-5" aria-hidden />
      </span>
      <p className="text-base font-semibold tracking-[-0.01em] text-slate-900">{title}</p>
      {hint && <p className="mt-1 max-w-sm text-sm text-slate-500">{hint}</p>}
    </div>
  );
}

/** Grey placeholder block shown while data loads. */
export function Skeleton({ className = '' }: { className?: string }) {
  return <div className={`animate-pulse rounded-lg bg-slate-200/70 ${className}`} aria-hidden />;
}

/** A few placeholder rows for a list or table that is still loading. */
export function SkeletonRows({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-3 p-4" role="status" aria-label="Loading">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex items-center gap-3">
          <Skeleton className="h-5 w-16" />
          <Skeleton className="h-4 flex-1" />
          <Skeleton className="h-4 w-24" />
        </div>
      ))}
    </div>
  );
}

/**
 * Page title with an optional eyebrow (dot + small label), an optional accent word in the
 * italic serif after the title, a description and actions on the right.
 */
export function PageHeader({
  title,
  accent,
  eyebrow,
  description,
  actions,
}: {
  title: string;
  accent?: string;
  eyebrow?: string;
  description?: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div>
        {eyebrow && (
          <p className="mb-2 inline-flex items-center gap-2 text-sm font-medium text-slate-600">
            <span className="size-2 rounded-full bg-indigo-600" aria-hidden />
            {eyebrow}
          </p>
        )}
        <h1 className="text-3xl font-semibold tracking-[-0.03em] text-slate-900 sm:text-4xl">
          {title}
          {accent && (
            <>
              {' '}
              <em className="accent-serif">{accent}</em>
            </>
          )}
        </h1>
        {description && <p className="mt-2 max-w-2xl text-sm text-slate-500">{description}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

/** White (paper) card used for page sections. */
export function Card({ className = '', children }: { className?: string; children: React.ReactNode }) {
  return <div className={`rounded-2xl border border-slate-200 bg-white shadow-xs ${className}`}>{children}</div>;
}
