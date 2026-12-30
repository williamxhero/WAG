import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { replay, sources } from '../scripts/spec138-replay.mjs';
import { checkReviewedComments, reviewReservations } from '../scripts/spec138-reservations.mjs';

const read = file => readFileSync(new URL('../' + file, import.meta.url));
const evidence = JSON.parse(read('docs/spec138-reservations-20261229.json'));
const files = sources.map(read);

test('December reservation counters reconcile without treating posts as hourly data or charges', () => {
  const result = reviewReservations(evidence, files);
  assert.deepEqual(result, {
    month: '2026-12', observed_at: '2026-12-29T07:12:13.736Z',
    providers: { baidu: { reservations: 12, reserved_cents: 0 },
      aliyun: { reservations: 13, reserved_cents: 13 }, tencent: { reservations: 11, reserved_cents: 33 } },
    reserved_cents: 46, within_limits: true, settled_cents: null, reviewed: 18, reviewed_with_id: 6,
    archived: 18, archived_without_start: 3, archived_unsent: 3, unallocated_comments: 1, hourly_groups: 16,
  });
  const windows = files.map(file => Buffer.from(file.toString().replace(/\r?\n/g, '\r\n')));
  assert.deepEqual(reviewReservations(evidence, windows), result);
});

test('matching totals alone cannot hide swapped days, duplicate receipts or an unallocated claim', () => {
  for (const mutate of [
    r => r.ledger.daily[0].calls++,
    r => r.ledger.daily[0].day = '2026-12-18',
    r => r.ledger.daily.push(r.ledger.daily[0]),
    r => r.ledger.observed_at = '2026-12-28T20:00:00Z',
    r => r.ledger.providers.baidu.reservations++,
    r => r.ledger.providers.tencent.reserved_cents--,
    r => r.ledger.reserved_cents++,
    r => r.reviewed_comments[0].source = r.unallocated_comment.source,
    r => r.reviewed_comments[1].global_after_cents++,
    r => r.reviewed_comments[1].posted_at = '2026-12-18T18:10:33Z',
    r => r.reviewed_comments[0].reservations[0].reserved_cents = 0,
    r => r.reviewed_comments[1].reservations[0].observation_id = JSON.parse(files[0]).observations[0].observation_id,
    r => r.reviewed_comments[1].reservations[0].observation_id = JSON.parse(files[3]).observation_id,
    r => r.reviewed_comments.push(r.reviewed_comments[0]),
    r => r.unallocated_comment.reservations = [],
    r => r.source_reports.pop(),
  ]) {
    const copy = structuredClone(evidence);
    mutate(copy);
    assert.throws(() => reviewReservations(copy, files), /Inconsistent/);
  }
});

test('intermediate counter movements, unsent charges and source digest changes cannot be dropped', () => {
  for (const [i, mutate] of [
    [1, r => r.read_only_ledger.previous_snapshot_cny_reserved = 0],
    [1, r => r.read_only_ledger.day_calls.baidu--],
    [2, r => r.before.monthly.tencent[1]--],
    [2, r => r.after.daily.aliyun++],
    [3, r => r.reserved_cents = 1],
  ]) {
    const copy = structuredClone(evidence);
    const changed = [...files];
    const data = JSON.parse(files[i]);
    mutate(data);
    changed[i] = Buffer.from(JSON.stringify(data));
    assert.throws(() => reviewReservations(copy, changed), /Inconsistent/);
    copy.source_reports = replay(changed).source_reports;
    assert.throws(() => reviewReservations(copy, changed), /Inconsistent/);
  }
});

test('comment export verification binds exact text, posted time and retained observation IDs', () => {
  const copy = structuredClone(evidence);
  const rows = [...copy.reviewed_comments, copy.unallocated_comment].map(item => {
    const body = 'fixture\n' + (item.reservations ?? []).map(r => r.observation_id).join('\n');
    item.body_sha256 = createHash('sha256').update(body).digest('hex');
    return { html_url: item.source, created_at: item.posted_at, body: body.replaceAll('\n', '\r\n') };
  });
  checkReviewedComments(copy, rows);
  assert.throws(() => checkReviewedComments(copy, rows.slice(0, -1)), /Inconsistent/);
  assert.throws(() => checkReviewedComments(copy, [...rows, rows[0]]), /Inconsistent/);
  for (const patch of [{ body: 'edited' }, { created_at: rows[1].created_at }]) {
    assert.throws(() => checkReviewedComments(copy, [{ ...rows[0], ...patch }, ...rows.slice(1)]), /Inconsistent/);
  }
  copy.reviewed_comments[0].reservations[0].observation_id = 'unrelated';
  assert.throws(() => checkReviewedComments(copy, rows), /Inconsistent/);
});
