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
  const result = replay(archive);
  assert.deepEqual(result.source_reports.slice(0, 2), first.source_reports);
  assert.deepEqual(replay(archive.slice(0, 2)).hourly, first.hourly);
  assert.deepEqual(replay(archive.slice(0, 3)).hourly, second.hourly);
  assert.equal(result.excluded_ids.length, second.excluded_legacy_rows);
  assert.equal(result.hourly.length, 13);
  const total = key => result.hourly.reduce((n, row) => n + row[key], 0);
  assert.equal(total('attempted'), 12);
  assert.equal(total('other_not_attempted'), 2);
  assert.equal(result.hourly.at(-1).other_not_attempted, 1);
  assert.deepEqual(replay(archive.map(bytes => Buffer.from(bytes.toString().replace(/\r?\n/g, '\r\n')))), result);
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
