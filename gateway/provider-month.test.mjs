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
  function bills(amounts = [0, 1, 2], month = '2024-02') {
    const lines = ['utc_month,provider,settled_cny_cents,statement_sha256'];
    for (const [i, name] of ['baidu', 'aliyun', 'tencent'].entries()) {
      const doc = 'private statement ' + name + ' ' + amounts[i];
      writeFileSync(path.join(directory, name + '.statement'), doc);
      lines.push([month, name, amounts[i], createHash('sha256').update(doc).digest('hex')].join(','));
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
  assert.deepEqual(result.next_allocation, { month: '2024-03', applied: false, reason: 'retain_split',
    limits_cents: { baidu: 0, aliyun: 500, tencent: 500 } });
  assert.equal(JSON.stringify(result).includes('private statement'), false);
  assert.deepEqual(readFileSync(f.databasePath), before);
  for (const month of ['2024-03', '2024-04', '2024-13', '2024-2']) {
    assert.throws(() => readClosedProviderMonth(month, f.options));
  }
});

test('zero settlement does not conceal historical daily reservations over the current free limit', t => {
  const f = fixture(t);
  const db = new DatabaseSync(f.databasePath);
  try {
    db.exec(`INSERT INTO daily_usage VALUES ('baidu','2024-02-01',100), ('baidu','2024-02-02',51);
             UPDATE monthly_usage SET calls=152 WHERE provider='baidu' AND month='2024-02'`);
  } finally { db.close(); }
  const before = readFileSync(f.databasePath);
  const report = f.run();
  assert.equal(report.within_limit, true);
  assert.equal(report.covered_by_reservations, true);
  assert.equal(report.within_call_limits, false);
  assert.equal(report.providers.baidu.peak_daily_reservations, 100);
  assert.equal(report.providers.baidu.days_over_limit, 2);
  assert.equal(report.providers.baidu.daily_call_limit, 50);
  assert.equal(report.providers.baidu.within_call_limits, false);
  assert.equal(report.providers.aliyun.within_call_limits, true);
  assert.equal(report.providers.aliyun.monthly_call_limit, null);
  assert.equal(report.next_allocation.reason, 'review_discrepancy');
  assert.equal(report.next_allocation.limits_cents, null);
  assert.deepEqual(readFileSync(f.databasePath), before);
});

test('31-day month can exceed Baidu monthly reservations without any daily overage', t => {
  const f = fixture(t);
  const db = new DatabaseSync(f.databasePath);
  try {
    const add = db.prepare("INSERT INTO daily_usage VALUES ('baidu',?,50)");
    for (let day = 1; day <= 30; day++) add.run('2024-01-' + String(day).padStart(2, '0'));
    db.exec("INSERT INTO monthly_usage VALUES ('baidu','2024-01',1500,0)");
    f.bills([0, 0, 0], '2024-01');
    const run = () => reconcile(f.directory, '2024-01', f.options);
    const exact = run();
    assert.equal(exact.within_call_limits, true);
    assert.equal(exact.providers.baidu.monthly_call_limit, 1500);
    assert.equal(exact.providers.tencent.peak_daily_reservations, 0);
    assert.equal(exact.next_allocation.reason, 'retain_split');
    db.exec(`INSERT INTO daily_usage VALUES ('baidu','2024-01-31',1);
             UPDATE monthly_usage SET calls=1501 WHERE provider='baidu' AND month='2024-01'`);
    const report = run();
    assert.equal(report.providers.baidu.days_over_limit, 0);
    assert.equal(report.providers.baidu.within_call_limits, false);
    assert.equal(report.within_call_limits, false);
    assert.equal(report.within_limit, true);
    assert.equal(report.settled_cents, 0);
    assert.equal(report.next_allocation.limits_cents, null);
  } finally { db.close(); }
});

test('closed Tencent totals below the current tariff remain reviewable without approving the shortfall', t => {
  const f = fixture(t);
  const db = new DatabaseSync(f.databasePath);
  try {
    db.exec("UPDATE monthly_usage SET cents=2 WHERE provider='tencent'");
    const before = readFileSync(f.databasePath);
    const result = f.run();
    assert.equal(result.providers.tencent.reserved_cents, 2);
    assert.equal(result.providers.tencent.reservation_shortfall_cents, 1);
    assert.equal(result.providers.tencent.difference_cents, 0);
    assert.equal(result.covered_by_reservations, true);
    assert.equal(result.within_limit, true);
    assert.equal(result.reservation_shortfall_cents, 1);
    assert.equal(result.next_allocation.reason, 'review_discrepancy');
    assert.equal(result.next_allocation.limits_cents, null);
    assert.deepEqual(readFileSync(f.databasePath), before);
    f.bills([0, 1, 3]);
    assert.equal(f.run().covered_by_reservations, false);
    db.exec("UPDATE monthly_usage SET cents=1 WHERE provider='tencent'");
    assert.throws(f.run, { kind: 'budget_storage_error' });
  } finally { db.close(); }
});

test('no cross-provider offsets, no tolerance for paid Baidu or exceeding individual limits', t => {
  const f = fixture(t);
  for (const [amounts, within] of [[[0, 2, 0], true], [[1, 0, 0], false], [[0, 501, 0], false],
                                  [[0, 500, 500], true], [[0, 500, 501], false]]) {
    f.bills(amounts);
    const result = f.run();
    assert.equal(result.within_limit, within);
    assert.equal(result.covered_by_reservations, false);
    assert.equal(result.next_allocation.limits_cents, null);
    assert.equal(result.next_allocation.reason, 'review_discrepancy');
  }
});

test('allocation review respects reservations, frozen provider caps and whole requests without changing the ledger', t => {
  for (const [ali, ten] of [[500, 3], [1, 498], [500, 498], [499, 498]]) {
    const f = fixture(t);
    const filename = path.join(f.directory, 'capacity.sqlite');
    let clock = Date.parse('2024-02-01T12:00:00Z');
    const options = { databasePath: filename, now: () => clock };
    const ledger = createPersistentBudgetLedger({ ...options, initialize: true });
    try {
      for (let day = 0; day < 29; day++) {
        for (const [provider, total, price, cap] of [['aliyun', ali, 1, 20], ['tencent', ten, 3, 12]]) {
          for (let n = 0; n < cap && (day * cap + n) * price < total; n++) {
            assert.equal(ledger.reserve(provider, price).allowed, true);
          }
        }
        clock += 86400000;
      }
    } finally { ledger.close(); }
    const before = readFileSync(filename);
    const plan = reconcile(f.directory, '2024-02', options).next_allocation;
    assert.equal(plan.applied, false);
    assert.equal(plan.reason, 'retain_split');
    assert.deepEqual(plan.exhausted_providers, [
      ...(ali === 500 ? ['aliyun'] : []), ...(ten === 498 ? ['tencent'] : []),
    ]);
    assert.deepEqual(plan.limits_cents, { baidu: 0, aliyun: 500, tencent: 500 });
    assert.ok(Object.values(plan.limits_cents).every(value => value <= 500));
    assert.ok(Object.values(plan.limits_cents).reduce((sum, value) => sum + value, 0) <= 1000);
    assert.deepEqual(readFileSync(filename), before);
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
