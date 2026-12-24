import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import { mkdtempSync, rmSync, writeFileSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { createPersistentBudgetLedger } from './provider-budget.mjs';
import { readClosedProviderMonth } from './provider-routing.mjs';
import { reconcile } from './provider-month.mjs';

function fixture(t) {
  const directory = mkdtempSync(path.join(tmpdir(), 'wag-month-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const databasePath = path.join(directory, 'budget.sqlite');
  let clock = Date.parse('2024-02-29T23:59:59.999Z');
  const options = { databasePath, now: () => clock };
  const ledger = createPersistentBudgetLedger({ ...options, initialize: true });
  try {
    for (const [name, cost] of [['baidu', 0], ['aliyun', 1], ['tencent', 3]]) {
      assert.equal(ledger.reserve(name, cost).allowed, true);
    }
    clock++;
    assert.equal(ledger.reserve('aliyun', 100).allowed, true);
  } finally { ledger.close(); }
  const csv = path.join(directory, 'settled.csv');
  function bills(amounts = [0, 1, 2]) {
    const lines = ['utc_month,provider,settled_cny_cents,statement_sha256'];
    for (const [i, name] of ['baidu', 'aliyun', 'tencent'].entries()) {
      const doc = 'private statement ' + name + ' ' + amounts[i];
      writeFileSync(path.join(directory, name + '.statement'), doc);
      lines.push(['2024-02', name, amounts[i], createHash('sha256').update(doc).digest('hex')].join(','));
    }
    writeFileSync(csv, lines.join('\r\n') + '\r\n');
  }
  bills();
  return { directory, databasePath, options, csv, bills, run: () => reconcile(directory, '2024-02', options) };
}

test('closed leap month excludes March and preserves ledger bytes and private statements', t => {
  const f = fixture(t);
  const before = readFileSync(f.databasePath);
  const result = f.run();
  assert.equal(result.reserved_cents, 4);
  assert.equal(result.settled_cents, 3);
  assert.equal(result.providers.tencent.difference_cents, -1);
  assert.equal(result.providers.baidu.reservations, 1);
  assert.equal(result.covered_by_reservations, true);
  assert.equal(result.within_limit, true);
  assert.equal(JSON.stringify(result).includes('private statement'), false);
  assert.deepEqual(readFileSync(f.databasePath), before);
  for (const month of ['2024-03', '2024-04', '2024-13', '2024-2']) {
    assert.throws(() => readClosedProviderMonth(month, f.options));
  }
});

test('no cross-provider offsets, no tolerance for paid Baidu or exceeding individual limits', t => {
  const f = fixture(t);
  for (const [amounts, within] of [[[0, 2, 0], true], [[1, 0, 0], false], [[0, 501, 0], false],
                                  [[0, 500, 500], true], [[0, 500, 501], false]]) {
    f.bills(amounts);
    const result = f.run();
    assert.equal(result.within_limit, within);
    assert.equal(result.covered_by_reservations, false);
  }
});

test('incomplete, stale, repeated or fractional rows and changed evidence stop reconciliation', t => {
  const f = fixture(t);
  const lines = readFileSync(f.csv, 'utf8').trim().split('\r\n');
  for (const data of [lines.slice(0, 3), [...lines, lines[1]], [...lines.slice(0, 3), lines[2]],
    lines.map(line => line.replace('2024-02', '2024-01')), lines.map(line => line.replace(',2,', ',2.1,'))]) {
    writeFileSync(f.csv, data.join('\n'));
    assert.throws(f.run);
  }
  f.bills();
  writeFileSync(path.join(f.directory, 'baidu.statement'), 'private change');
  assert.throws(f.run);
  const cli = spawnSync(process.execPath, [fileURLToPath(new URL('./provider-month.mjs', import.meta.url)),
    '2024-02', f.directory], { encoding: 'utf8' });
  assert.equal(cli.status, 1);
  assert.equal(cli.stdout, '');
  assert.ok(!cli.stderr.includes(f.directory));
});

test('closed-month lookup rejects missing storage and impossible or missing daily counters', t => {
  const f = fixture(t);
  const db = new DatabaseSync(f.databasePath);
  try {
    db.exec("UPDATE daily_usage SET day='2024-02-30' WHERE provider='baidu'");
    assert.throws(f.run);
    db.exec("DELETE FROM daily_usage WHERE provider='baidu'");
    assert.throws(f.run);
  } finally { db.close(); }
  assert.throws(() => readClosedProviderMonth('2024-02', { databasePath: path.join(f.directory, 'missing.sqlite') }));
});
