// Small helpers for the assistant page (R6), kept free of React so Node's test runner can check
// them (assistant.test.mjs).

// The browser's IANA timezone (such as Asia/Karachi), sent with each question so that "today"
// means the asker's day. Undefined when the browser gives none; the AI service then uses its own
// default. The API checks the name again.
export function browserTimeZone(
  resolve: () => string | undefined = () => Intl.DateTimeFormat().resolvedOptions().timeZone,
): string | undefined {
  try {
    const zone = resolve();
    return zone && zone.length <= 64 ? zone : undefined;
  } catch {
    return undefined;
  }
}
