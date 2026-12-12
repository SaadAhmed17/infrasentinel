// Tests for api-client.ts with Node's built-in test runner (no extra packages):
//   pnpm --filter web test
// Node 24 runs the TypeScript file directly. fetch, localStorage and window are replaced by
// small fakes, so no browser or API is needed.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { apiClient, ApiRequestError, isUnverifiedEmailError, signInErrorMessage } from './api-client.ts';

let calls; // every fetch call: { url, options }
let responses; // queued fake responses, served in order

function jsonResponse(status, body) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

beforeEach(() => {
  calls = [];
  responses = [];
  const store = new Map();
  globalThis.localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
  globalThis.window = { location: { href: 'http://localhost:3000/login' } };
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return responses.shift();
  };
});

test('a wrong email or password raises a 401 error and does not reload the page', async () => {
  responses.push(jsonResponse(401, { message: 'Invalid credentials', error: 'Unauthorized', statusCode: 401 }));

  const err = await apiClient.post('/auth/login', { email: 'a@b.com', password: 'wrong' }).catch((e) => e);

  assert.ok(err instanceof ApiRequestError);
  assert.equal(err.status, 401);
  assert.equal(signInErrorMessage(err), 'Incorrect email or password.');
  assert.equal(calls.length, 1, 'no token refresh is attempted');
  assert.equal(window.location.href, 'http://localhost:3000/login', 'the page is not reloaded');
});

test('an expired or used invitation shows the API message instead of redirecting', async () => {
  responses.push(jsonResponse(401, { message: 'This invitation has expired', error: 'Unauthorized', statusCode: 401 }));

  const err = await apiClient.post('/auth/accept-invitation', { token: 't', password: 'p' }).catch((e) => e);

  assert.equal(err.message, 'This invitation has expired');
  assert.equal(calls.length, 1);
  assert.equal(window.location.href, 'http://localhost:3000/login');
});

test('an expired session still refreshes once and retries the request', async () => {
  localStorage.setItem('accessToken', 'old-access');
  localStorage.setItem('refreshToken', 'refresh');
  responses.push(
    jsonResponse(401, { message: 'Unauthorized', error: 'Unauthorized', statusCode: 401 }),
    jsonResponse(200, { accessToken: 'new-access', refreshToken: 'new-refresh' }),
    jsonResponse(200, [{ id: 's1' }]),
  );

  const servers = await apiClient.get('/servers');

  assert.deepEqual(servers, [{ id: 's1' }]);
  assert.equal(calls.length, 3);
  assert.match(calls[1].url, /\/auth\/refresh$/);
  assert.equal(calls[2].options.headers.Authorization, 'Bearer new-access');
});

test('an expired session that cannot be refreshed still signs the user out', async () => {
  localStorage.setItem('accessToken', 'old-access');
  responses.push(jsonResponse(401, { message: 'Unauthorized', error: 'Unauthorized', statusCode: 401 }));

  await assert.rejects(apiClient.get('/servers'), /Session expired/);
  assert.equal(localStorage.getItem('accessToken'), null);
  assert.equal(window.location.href, '/login');
});

test('an unverified account gets the API message and is recognised, without a reload', async () => {
  responses.push(
    jsonResponse(403, {
      message: 'Please verify your email address before signing in.',
      error: 'Forbidden',
      statusCode: 403,
    }),
  );

  const err = await apiClient.post('/auth/login', { email: 'a@b.com', password: 'right' }).catch((e) => e);

  assert.equal(isUnverifiedEmailError(err), true);
  assert.equal(signInErrorMessage(err), 'Please verify your email address before signing in.');
  assert.equal(isUnverifiedEmailError(new ApiRequestError('Incorrect', 401)), false);
  assert.equal(calls.length, 1);
});

for (const path of ['/auth/verify-email', '/auth/reset-password']) {
  test(`a used or expired emailed link (${path}) shows the API message and never redirects`, async () => {
    localStorage.setItem('accessToken', 'some-session'); // even when someone is signed in in this browser
    localStorage.setItem('refreshToken', 'refresh');
    responses.push(jsonResponse(401, { message: 'This link is invalid or has expired.', error: 'Unauthorized', statusCode: 401 }));

    const err = await apiClient.post(path, { token: 't', newPassword: 'longenough' }).catch((e) => e);

    assert.equal(err.message, 'This link is invalid or has expired.');
    assert.equal(calls.length, 1, 'no token refresh is attempted');
    assert.equal(localStorage.getItem('accessToken'), 'some-session', 'the session is not wiped');
    assert.equal(window.location.href, 'http://localhost:3000/login');
  });
}

test('other errors keep their own message', () => {
  assert.equal(signInErrorMessage(new ApiRequestError('Email already in use', 409)), 'Email already in use');
  assert.equal(signInErrorMessage(new TypeError('Failed to fetch')), 'Could not reach the server. Please try again in a moment.');
});
