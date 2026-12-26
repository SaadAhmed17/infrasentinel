// Tests for assistant.ts with Node's built-in test runner (no extra packages):
//   pnpm --filter web test
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { answerStyle, browserTimeZone, showSuggestions } from './assistant.ts';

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

test('each kind of answer that is not from the evidence has its own label and bubble', () => {
  const kinds = ['declined', 'not_recorded', 'clarify', 'not_visible', 'insufficient'];
  const styles = kinds.map((k) => answerStyle(k));
  assert.ok(styles.every((s) => s && s.label && s.bubble));
  assert.equal(new Set(styles.map((s) => s.label)).size, kinds.length);
  assert.equal(new Set(styles.map((s) => s.bubble)).size, kinds.length);
  assert.match(answerStyle('not_recorded').label, /not recorded/i);
  assert.match(answerStyle('not_visible').label, /can't be seen/i);
});

test('an ordinary answer, or a kind the page does not know, keeps the normal style', () => {
  assert.equal(answerStyle(undefined), null);
  assert.equal(answerStyle(null, false), null);
  assert.equal(answerStyle('something_new'), null);
  assert.equal(answerStyle('constructor'), null);
  assert.equal(answerStyle('toString'), null);
});

test('an answer that only says nothing was found still gets the nothing-found style', () => {
  assert.deepEqual(answerStyle(undefined, true), answerStyle('insufficient'));
});

test('the example questions show only until the first question of a conversation', () => {
  assert.equal(showSuggestions([]), true);
  assert.equal(showSuggestions([{ role: 'user' }]), false); // already while the answer is loading
  assert.equal(showSuggestions([{ role: 'user' }, { role: 'assistant' }]), false);
});

test('a reindex note alone does not hide the example questions', () => {
  assert.equal(showSuggestions([{ role: 'assistant' }]), true);
});
