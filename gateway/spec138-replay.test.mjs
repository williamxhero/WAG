import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { replay, sources } from '../scripts/spec138-replay.mjs';

const read = path => readFileSync(new URL('../' + path, import.meta.url));
const archive = sources.map(read);
const report = name => JSON.parse(read('docs/spec138-provider-' + name + '-20261229.json'));

test('replay matches both published summaries and accounts for the later refusal', () => {
  const first = report('supply-summary');
  const second = report('e4-hourly');
  const result = replay(archive.slice(0, 4));
  assert.deepEqual(result.source_reports.slice(0, 2), first.source_reports);
  assert.deepEqual(replay(archive.slice(0, 2)).hourly, first.hourly);
  assert.deepEqual(replay(archive.slice(0, 3)).hourly, second.hourly);
  assert.equal(result.excluded_ids.length, second.excluded_legacy_rows);
  assert.equal(result.hourly.length, 13);
  const total = key => result.hourly.reduce((n, row) => n + row[key], 0);
  assert.equal(total('attempted'), 12);
  assert.equal(total('other_not_attempted'), 2);
  assert.equal(result.hourly.at(-1).other_not_attempted, 1);
});

test('controlled sample excludes the configuration failure from dispatch and latency', () => {
  const result = replay(archive);
  assert.deepEqual(replay(archive.map(bytes => Buffer.from(bytes.toString().replace(/\r?\n/g, '\r\n')))), result);
  assert.deepEqual(result.hourly.slice(0, 13), replay(archive.slice(0, 4)).hourly);
  assert.equal(result.hourly.length, 16);
  const latest = result.hourly.slice(13);
  for (const row of latest) {
    assert.equal(row.hour, '2026-12-28T23:00:00.000Z');
    assert.equal(row.attempted, 1);
    assert.equal(row.latency_samples, 1);
    assert.equal(row.headers.latency_samples, 1);
    assert.equal(row.other_not_attempted, Number(row.provider === 'baidu'));
    assert.equal(row.success_rate, Number(row.provider !== 'tencent'));
    assert.equal(row.empty, 0);
    assert.deepEqual(row.e4counts, row.provider === 'tencent' ? undefined :
      { observations: 1, claimed: 10, unknown: 0 });
  }
  assert.equal(latest.find(row => row.provider === 'baidu').p95_ms, 559);
});

test('controlled sample rejects inconsistent reservations, dispatches and date evidence', () => {
  for (const mutate of [
    data => data.budget_after.daily_calls.baidu++,
    data => data.budget_after.monthly_calls.tencent--,
    data => data.budget_after.monthly_reserved_cents.aliyun++,
    data => data.budget_before.global_monthly_reserved_cents++,
    data => data.budget_after.daily_date = '2026-12-29',
    data => data.observations[0].reserved_cents++,
    data => data.observations[1].reserved_cents++,
    data => data.observations[1].observation_id = data.observations[0].observation_id,
    data => delete data.observations[2].e4counts,
    data => data.observations[2].e4counts.claimed--,
    data => data.observations[3].status = 'empty',
    data => data.observations.shift(),
  ]) {
    const data = JSON.parse(archive[4]);
    mutate(data);
    assert.throws(() => replay([...archive.slice(0, 4), Buffer.from(JSON.stringify(data))]), /Invalid/);
  }
});

test('replay fails on changed archives, duplicate IDs and malformed late rows', () => {
  const changed = [...archive];
  changed[0] = Buffer.concat([changed[0], Buffer.from(' ')]);
  assert.throws(() => replay(changed), /digest/);
  const refusal = JSON.parse(archive[3]);
  for (const patch of [
    { observation_id: JSON.parse(archive[0]).observations[0].observation_id },
    { observation_id: JSON.parse(archive[2]).observations[0].observation_id },
    { started_at: null },
  ]) {
    changed.splice(0, 4, ...archive.slice(0, 3), Buffer.from(JSON.stringify({ ...refusal, ...patch })));
    assert.throws(() => replay(changed), /duplicate|Invalid/);
  }
});
