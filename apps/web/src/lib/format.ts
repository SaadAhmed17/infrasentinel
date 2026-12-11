/** "just now", "5 min ago", "3 h ago", "2 d ago" */
export function timeAgo(date: string | Date | null): string {
  if (!date) return 'never';
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(date).getTime()) / 1000));
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

/** Date and time in the viewer's locale, e.g. for a tooltip next to timeAgo. */
export function dateTime(date: string | Date): string {
  return new Date(date).toLocaleString();
}
