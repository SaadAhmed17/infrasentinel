// Tests for assistant.ts with Node's built-in test runner (no extra packages):
//   pnpm --filter web test
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { browserTimeZone } from './assistant.ts';

test("the browser's timezone is sent as it is", () => {
  assert.equal(browserTimeZone(() => 'Europe/London'), 'Europe/London');
  assert.equal(browserTimeZone(() => 'Asia/Karachi'), 'Asia/Karachi');
});

test('without a timezone from the browser, none is sent', () => {
  assert.equal(browserTimeZone(() => undefined), undefined);
  assert.equal(browserTimeZone(() => ''), undefined);
  assert.equal(
    browserTimeZone(() => {
      throw new RangeError('no Intl support');
    }),
    undefined,
  );
});

test('a name longer than any timezone is not sent', () => {
  assert.equal(browserTimeZone(() => 'A/' + 'x'.repeat(63)), undefined);
});

test('by default it reads the real browser setting', () => {
  assert.equal(browserTimeZone(), Intl.DateTimeFormat().resolvedOptions().timeZone);
});
