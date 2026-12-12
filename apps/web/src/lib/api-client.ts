const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:3001';

interface ApiError {
  message: string | string[];
  error: string;
  statusCode: number;
}

/** An error response from the API, with its HTTP status (401, 409, ...). */
export class ApiRequestError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiRequestError';
    this.status = status;
  }
}

// Requests that check a password, an invitation or an emailed link. A 401 from them means the
// details were wrong, not that a session expired, so they must not trigger the refresh-and-redirect
// below (that reloaded /login and wiped the error message before the user could see it).
const CREDENTIAL_PATHS = [
  '/auth/login',
  '/auth/signup',
  '/auth/accept-invitation',
  '/auth/verify-email',
  '/auth/resend-verification',
  '/auth/forgot-password',
  '/auth/reset-password',
];

/** The message the sign-in form shows for a failed attempt. */
export function signInErrorMessage(err: unknown): string {
  if (err instanceof ApiRequestError && err.status === 401) return 'Incorrect email or password.';
  if (err instanceof TypeError) return 'Could not reach the server. Please try again in a moment.'; // fetch failed
  return err instanceof Error ? err.message : 'Sign-in failed. Please try again.';
}

/** True when sign-in was refused only because the account's email address isn't verified yet. */
export function isUnverifiedEmailError(err: unknown): boolean {
  return err instanceof ApiRequestError && err.status === 403;
}

async function refreshAccessToken(): Promise<string | null> {
  const refreshToken = localStorage.getItem('refreshToken');
  if (!refreshToken) return null;

  try {
    const res = await fetch(`${API_BASE_URL}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refreshToken }),
    });
    if (!res.ok) return null;

    const data = await res.json();
    localStorage.setItem('accessToken', data.accessToken);
    localStorage.setItem('refreshToken', data.refreshToken);
    return data.accessToken;
  } catch {
    return null;
  }
}

async function apiFetch<T>(path: string, options: RequestInit = {}, isRetry = false): Promise<T> {
  const token = typeof window !== 'undefined' ? localStorage.getItem('accessToken') : null;

  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers: {
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...options.headers,
    },
  });

  // If unauthorized and we haven't already retried, try refreshing once, then retry the original request
  if (res.status === 401 && !isRetry && !CREDENTIAL_PATHS.includes(path)) {
    const newToken = await refreshAccessToken();
    if (newToken) {
      return apiFetch<T>(path, options, true);
    }
    // Refresh failed too — clear tokens and force a real re-login
    localStorage.removeItem('accessToken');
    localStorage.removeItem('refreshToken');
    window.location.href = '/login';
    throw new Error('Session expired, please log in again');
  }

  if (!res.ok) {
    const errorBody: ApiError = await res.json();
    throw new ApiRequestError(
      Array.isArray(errorBody.message) ? errorBody.message.join(', ') : errorBody.message,
      res.status,
    );
  }

  return res.json();
}

export const apiClient = {
  get: <T>(path: string) => apiFetch<T>(path, { method: 'GET' }),
  post: <T>(path: string, body: unknown) =>
    apiFetch<T>(path, { method: 'POST', body: JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) =>
    apiFetch<T>(path, { method: 'PATCH', body: JSON.stringify(body) }),
  delete: <T>(path: string) => apiFetch<T>(path, { method: 'DELETE' }),
};