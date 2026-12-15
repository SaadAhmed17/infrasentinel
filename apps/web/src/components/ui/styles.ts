// Shared Ledger class strings for form fields and tables, so every page looks the same.
// Theme classes only (slate / indigo), so the dark theme keeps working.

/** Text input or select without layout: add width/margin where it is used. */
export const INPUT =
  'rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 transition-colors focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20';

/** Full-width field that sits under a LABEL. */
export const FIELD = `mt-1 w-full ${INPUT}`;

export const LABEL = 'block text-sm font-medium text-slate-700';

/** Table, header row, header cell, body row and body cell. */
export const TABLE = 'w-full text-sm';
export const THEAD_ROW = 'border-b border-slate-200 text-left text-xs font-medium text-slate-500';
export const TH = 'px-5 py-3 font-medium';
export const TR = 'border-b border-slate-100 last:border-0 transition-colors hover:bg-slate-50';
export const TD = 'px-5 py-3';
