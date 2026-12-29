import assert from 'node:assert/strict';
import test from 'node:test';
import { mkdtempSync, rmSync, writeFileSync, unlinkSync, readFileSync, existsSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { createPersistentBudgetLedger, createBudgetedProviderSearch, readCurrentProviderReservations } from './provider-budget.mjs';
import { createProviderAdapter } from './provider-adapters.mjs';
import { createBudgetLedger } from './provider-contract.mjs';
import { createProviderRouting } from './provider-routing.mjs';
import { runProviderCanary } from '../scripts/provider-canary.mjs';

const NOW = Date.parse('2026-10-13T04:00:00Z');
function database(t) {
  const directory = mkdtempSync(path.join(process.env.CLAUDE_JOB_DIR ? path.join(process.env.CLAUDE_JOB_DIR, 'tmp') : tmpdir(), 'wag-budget-'));
  const databasePath = path.join(directory, 'budget.sqlite');
  const ledgers = [];
  t.after(() => {
    for (const ledger of ledgers) ledger.close();
    rmSync(directory, { recursive: true, force: true });
  });
  return { databasePath, open(options = {}) {
    const ledger = createPersistentBudgetLedger({ databasePath, now: () => NOW, ...options });
    ledgers.push(ledger);
    return ledger;
  } };
}

test('read-only open-month snapshot reports every retained UTC day without initializing or advancing the clock', t => {
  const f = database(t);
  let time = NOW;
  const now = () => time;
  const read = () => readCurrentProviderReservations({ databasePath: f.databasePath, now });
  assert.throws(read, /budget_storage_error/);
  assert.equal(existsSync(f.databasePath), false);
  const ledger = f.open({ initialize: true, now });
  ledger.reserve('tencent');
  ledger.reserve('baidu');
  ledger.reserve('baidu');
  time += 86400000;
  ledger.reserve('aliyun', 2);
  const before = readFileSync(f.databasePath);
  const expected = { schema: 'wag.provider-reservations.v1', observed_at: '2026-10-14T04:00:00.000Z',
    month: '2026-10', daily: [
      { day: '2026-10-13', provider: 'baidu', calls: 2 },
      { day: '2026-10-13', provider: 'tencent', calls: 1 },
      { day: '2026-10-14', provider: 'aliyun', calls: 1 },
    ], providers: { baidu: { reservations: 2, reserved_cents: 0 },
      aliyun: { reservations: 1, reserved_cents: 2 }, tencent: { reservations: 1, reserved_cents: 3 } },
    reserved_cents: 5 };
  assert.deepEqual(read(), expected);
  time = Date.parse('2026-11-01T00:00:00Z');
  const november = read();
  assert.equal(november.month, '2026-11');
  assert.deepEqual(november.daily, []);
  assert.equal(november.reserved_cents, 0);
  for (const provider of Object.values(november.providers)) {
    assert.deepEqual(provider, { reservations: 0, reserved_cents: 0 });
  }
  time = NOW;
  assert.throws(read, /budget_clock_regression/);
  time += 86400000;
  assert.deepEqual(read(), expected);
  assert.deepEqual(readFileSync(f.databasePath), before);
});

test('reservation snapshot rejects inconsistent live counters even when the global sum looks plausible', t => {
  const f = database(t);
  const writer = f.open({ initialize: true });
  writer.reserve('tencent');
  writer.close();
  const db = new DatabaseSync(f.databasePath);
  try { db.exec("UPDATE daily_usage SET calls=2 WHERE provider='tencent'"); }
  finally { db.close(); }
  assert.throws(() => readCurrentProviderReservations({ databasePath: f.databasePath, now: () => NOW }),
    /budget_storage_error/);
});

test('an HTTP 200 throttle with results consumes its reservation without poisoning the cache', async t => {
  const budget = database(t).open({ initialize: true });
  let sends = 0;
  const provider = createProviderAdapter({ name: 'aliyun', enabled: true, transport: async () => {
    sends++;
    const pageItems = [{ title: 'fixture', link: 'https://example.org/article' }];
    const body = sends === 1 ? { pageItems, error: { code: 'Throttling.User' } } : { pageItems };
    return { status: 200, body: JSON.stringify(body) };
  } });
  const dispatch = createBudgetedProviderSearch({ providers: [provider], budget, now: () => NOW });
  const input = { query: 'offline fixture' };
  const refused = await dispatch(input);
  assert.deepEqual(refused.results, []);
  assert.equal(refused.attempts[0].status, 'rate_limited');
  assert.equal(refused.reserved_cents, 1);
  assert.equal(sends, 1);
  assert.equal((await dispatch(input)).attempts[0].status, 'success');
  assert.equal((await dispatch(input)).attempts[0].status, 'cache_hit');
  assert.equal(sends, 2);
  assert.equal(budget.snapshot().globalMonthlyCents, 2);
});

test('committed reservations survive close/reopen and another ledger instance', t => {
  const fixture = database(t);
  const first = fixture.open({ initialize: true });
  assert.deepEqual(first.reserve('aliyun'), { allowed: true, dayCalls: 1, providerMonthlyCents: 1, globalMonthlyCents: 1 });
  first.close();
  const reopened = fixture.open();
  assert.equal(reopened.snapshot().providers.aliyun.monthlyCalls, 1);
  const second = fixture.open();
  assert.deepEqual(second.reserve('tencent'), { allowed: true, dayCalls: 1, providerMonthlyCents: 3, globalMonthlyCents: 4 });
  assert.equal(reopened.snapshot().globalMonthlyCents, 4);
});

test('daily caps persist while UTC day rollover preserves month spend', t => {
  let now = NOW;
  const ledger = database(t).open({ initialize: true, now: () => now });
  for (const [name, cap] of [['baidu', 50], ['aliyun', 20], ['tencent', 12]]) {
    for (let i = 0; i < cap; i++) assert.equal(ledger.reserve(name).allowed, true);
    assert.deepEqual(ledger.reserve(name), { allowed: false, reason: 'budget_exhausted' });
  }
  assert.equal(ledger.snapshot().globalMonthlyCents, 56);
  now = Date.parse('2026-10-14T00:00:00Z');
  assert.deepEqual(ledger.reserve('tencent'), { allowed: true, dayCalls: 1, providerMonthlyCents: 39, globalMonthlyCents: 59 });
});

test('Baidu stops before a 1501st dispatch even on a fresh UTC day and after reopening', async t => {
  const fixture = database(t);
  let instant = Date.parse('2026-10-01T12:00:00Z');
  const now = () => instant;
  const memory = createBudgetLedger({ now });
  fixture.open({ initialize: true, now }).close();
  const db = new DatabaseSync(fixture.databasePath);
  try {
    const insert = db.prepare('INSERT INTO daily_usage VALUES (?,?,?)');
    for (let day = 1; day <= 30; day++) {
      instant = Date.UTC(2026, 9, day, 12);
      const calls = day === 30 ? 49 : 50;
      insert.run('baidu', new Date(instant).toISOString().slice(0, 10), calls);
      for (let i = 0; i < calls; i++) assert.equal(memory.reserve('baidu').allowed, true);
      if (day < 30) assert.equal(memory.reserve('baidu').reason, 'budget_exhausted');
    }
    db.prepare('INSERT INTO monthly_usage VALUES (?,?,?,?)').run('baidu', '2026-10', 1499, 0);
  } finally { db.close(); }
  const ledger = fixture.open({ now });
  assert.equal(ledger.reserve('baidu').allowed, true);
  assert.equal(memory.reserve('baidu').allowed, true);
  ledger.close();
  instant = Date.parse('2026-10-31T00:00:00Z');
  const budget = fixture.open({ now });
  let sends = 0;
  const provider = createProviderAdapter({ name: 'baidu', enabled: true, transport: async () => {
    sends++;
    return { status: 200, body: '{"references":[]}' };
  } });
  const search = createBudgetedProviderSearch({ providers: [provider], budget, now });
  assert.equal((await search({ query: 'quota' })).attempts[0].status, 'budget_exhausted');
  assert.equal(memory.reserve('baidu').reason, 'budget_exhausted');
  assert.equal(sends, 0);
  assert.equal(budget.snapshot().providers.baidu.monthlyCalls, 1500);
  assert.equal(budget.snapshot().globalMonthlyCents, 0);
  instant = Date.parse('2026-11-01T00:00:00Z');
  assert.equal(memory.reserve('baidu').allowed, true);
  assert.equal((await search({ query: 'quota' })).attempts[0].status, 'empty');
  assert.equal(sends, 1);
  assert.equal(budget.snapshot().providers.baidu.monthlyCalls, 1);
});

test('historical Baidu counts remain readable but cannot authorize another send above the new cap', t => {
  const fixture = database(t);
  const budget = fixture.open({ initialize: true });
  const db = new DatabaseSync(fixture.databasePath);
  try {
    db.exec("INSERT INTO daily_usage VALUES ('baidu','2026-10-13',100); INSERT INTO monthly_usage VALUES ('baidu','2026-10',100,0)");
    assert.equal(budget.reserve('baidu').reason, 'budget_exhausted');
    assert.equal(budget.snapshot().providers.baidu.dailyCalls, 100);
    assert.equal(budget.reserve('aliyun').allowed, true);
    db.exec("UPDATE daily_usage SET calls=101 WHERE provider='baidu'; UPDATE monthly_usage SET calls=101 WHERE provider='baidu'");
    assert.throws(() => budget.reserve('aliyun'), { kind: 'budget_storage_error' });
  } finally { db.close(); }
});

test('a two-cent Tencent reservation still blocks active-month dispatch across all providers', t => {
  const fixture = database(t);
  const budget = fixture.open({ initialize: true });
  assert.throws(() => budget.reserve('tencent', 2), TypeError);
  assert.equal(budget.reserve('tencent').allowed, true);
  const db = new DatabaseSync(fixture.databasePath);
  try {
    db.exec("UPDATE monthly_usage SET cents=2 WHERE provider='tencent'");
    assert.throws(() => budget.snapshot(), { kind: 'budget_storage_error' });
    for (const provider of ['baidu', 'aliyun', 'tencent']) {
      assert.throws(() => budget.reserve(provider), { kind: 'budget_storage_error' });
    }
    assert.equal(db.prepare('SELECT sum(calls) AS calls FROM monthly_usage').get().calls, 1);
  } finally { db.close(); }
});

test('paid provider/global monthly limits and conservative costs cannot be bypassed by reopening', t => {
  const fixture = database(t);
  let now = NOW;
  const ledger = fixture.open({ initialize: true, now: () => now });
  assert.equal(ledger.reserve('aliyun', 500).allowed, true);
  assert.deepEqual(ledger.reserve('aliyun'), { allowed: false, reason: 'budget_exhausted' });
  assert.equal(ledger.reserve('tencent', 500).allowed, true);
  assert.equal(ledger.snapshot().globalMonthlyCents, 1000);
  const reopened = fixture.open();
  assert.deepEqual(reopened.reserve('aliyun'), { allowed: false, reason: 'budget_exhausted' });
  assert.deepEqual(ledger.reserve('other'), { allowed: false, reason: 'provider_unconfigured' });
  for (const [name, bad] of [['aliyun', 0], ['tencent', 1], ['baidu', 1], ['aliyun', -1], ['aliyun', 0.8], ['aliyun', NaN], ['aliyun', null]]) {
    assert.throws(() => ledger.reserve(name, bad), TypeError);
  }
  now = Date.parse('2026-11-01T00:00:00Z');
  assert.equal(ledger.reserve('aliyun').allowed, true);
  assert.equal(ledger.snapshot().globalMonthlyCents, 1);
  assert.equal(ledger.snapshot().providers.aliyun.monthlyCalls, 1);
  const smaller = database(t).open({ initialize: true, globalMonthlyCents: 3 });
  assert.equal(smaller.reserve('tencent').allowed, true);
  assert.deepEqual(smaller.reserve('tencent'), { allowed: false, reason: 'budget_exhausted' });
});

function clockBoundary(t, before, after, phase) {
  const fixture = database(t);
  let instant = Date.parse(before);
  const now = () => instant;
  fixture.open({ initialize: true, now }).close();
  const ledger = fixture.open({ now, openDatabase(filename) {
    const db = new DatabaseSync(filename);
    return {
      exec(sql) {
        db.exec(sql);
        if (sql === phase) instant = Date.parse(after);
      },
      prepare: sql => db.prepare(sql), close: () => db.close(),
    };
  } });
  return { fixture, ledger, now };
}

test('reservation uses the UTC month when the write lock is acquired', t => {
  const { ledger, now, fixture } = clockBoundary(t, '2026-10-31T23:59:59.999Z', '2026-11-01T00:00:00Z', 'BEGIN IMMEDIATE');
  assert.equal(ledger.reserve('aliyun', 500).allowed, true);
  const observer = fixture.open({ now });
  assert.equal(observer.snapshot().globalMonthlyCents, 500);
  assert.deepEqual(observer.reserve('aliyun'), { allowed: false, reason: 'budget_exhausted' });
});

test('a UTC rollover during commit keeps the charge but cannot authorize a new-day send', async t => {
  const { ledger, now, fixture } = clockBoundary(t, '2026-10-13T23:59:59.999Z', '2026-10-14T00:00:00Z', 'COMMIT');
  let sends = 0;
  const provider = createProviderAdapter({ name: 'aliyun', enabled: true, transport: async () => {
    sends++;
    return { status: 200, body: JSON.stringify({ pageItems: [] }) };
  } });
  const fallback = createProviderAdapter({ name: 'baidu', enabled: true, transport: async () => {
    sends++;
    return { status: 200, body: JSON.stringify({ references: [] }) };
  } });
  const search = createBudgetedProviderSearch({ budget: ledger, providers: [provider, fallback], now });
  const first = await search({ query: 'midnight' });
  assert.equal(sends, 0);
  assert.equal(first.reserved_cents, 1);
  assert.deepEqual(first.attempts, [{ provider: 'aliyun', status: 'budget_period_changed' }]);
  const observer = fixture.open({ now });
  assert.deepEqual(observer.snapshot().providers.aliyun, {
    day: '2026-10-14', month: '2026-10', dailyCalls: 0, monthlyCalls: 1, monthlyCents: 1,
  });
  assert.equal((await search({ query: 'midnight' })).attempts[0].status, 'empty');
  assert.equal(sends, 2);
  assert.equal(observer.snapshot().globalMonthlyCents, 2);
});

test('an already queued clock tick cannot intervene between a reservation and transport start', async t => {
  let instant = Date.parse('2026-10-31T23:59:59.999Z');
  const now = () => instant;
  const budget = database(t).open({ initialize: true, now });
  const calls = [];
  const provider = createProviderAdapter({ name: 'aliyun', enabled: true, transport: () => {
    calls.push(budget.snapshot());
    return { status: 200, body: JSON.stringify({ pageItems: [] }) };
  } });
  const search = createBudgetedProviderSearch({ budget, providers: [provider], now });
  queueMicrotask(() => { instant++; });
  const result = await search({ query: 'month end' });
  assert.equal(result.reserved_cents, 1);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].month, '2026-10');
  assert.equal(calls[0].globalMonthlyCents, 1);
  assert.equal(budget.snapshot().month, '2026-11');
});

async function deniedCanary(ledger, now) {
  let sends = 0;
  const adapter = createProviderAdapter({ name: 'aliyun', enabled: true, transport: async () => { sends++; } });
  const router = createProviderRouting({ budget: ledger, now, providers: [adapter] });
  const report = await runProviderCanary(['--provider', 'aliyun', '--query', 'rollover', '--confirm-send'], {
    runtimeFactory: () => ({ dispatch: router.dispatch, close: () => ledger.close() }),
  });
  assert.equal(sends, 0);
  return report;
}

test('canary reports the retained old-month reservation separately from the new balance', async t => {
  const { ledger, now, fixture } = clockBoundary(t, '2026-10-31T23:59:59.999Z', '2026-11-01T00:00:00Z', 'COMMIT');
  const report = await deniedCanary(ledger, now);
  assert.equal(report.status, 'budget_period_changed');
  assert.equal(report.spend_cents, 1);
  assert.deepEqual(report.budget, { month: '2026-11', globalMonthlyCents: 0, providers: {} });
  const prior = fixture.open({ now: () => Date.parse('2026-10-31T23:59:59.999Z') });
  assert.equal(prior.snapshot().globalMonthlyCents, 1);
});

test('invalid clock after commit preserves known canary spend without sending', async t => {
  const { ledger, now, fixture } = clockBoundary(t, '2026-10-13T04:00:00Z', 'invalid', 'COMMIT');
  const report = await deniedCanary(ledger, now);
  assert.equal(report.status, 'budget_clock_invalid');
  assert.equal(report.spend_cents, 1);
  assert.equal(report.budget, null);
  assert.equal(fixture.open().snapshot().globalMonthlyCents, 1);
});

test('clock regression during commit denies permission and preserves the high-water mark', t => {
  const { ledger, now, fixture } = clockBoundary(t, '2026-10-13T12:00:00Z', '2026-10-13T11:59:59Z', 'COMMIT');
  assert.deepEqual(ledger.reserve('aliyun'), { allowed: false, reason: 'budget_clock_regression', reservedCents: 1 });
  assert.throws(() => fixture.open({ now }).reserve('aliyun'), { kind: 'budget_clock_regression' });
  assert.equal(fixture.open({ now: () => Date.parse('2026-10-13T12:00:00Z') }).snapshot().globalMonthlyCents, 1);
});

test('clock rollback fails closed across instances and never reopens historical quota', t => {
  const fixture = database(t);
  let now = NOW;
  const ledger = fixture.open({ initialize: true, now: () => now });
  ledger.reserve('aliyun', 500);
  now = Date.parse('2026-11-01T00:00:00Z');
  ledger.reserve('aliyun');
  now = NOW;
  assert.throws(() => ledger.reserve('aliyun'), { kind: 'budget_clock_regression' });
  assert.throws(() => fixture.open().reserve('tencent'), { kind: 'budget_clock_regression' });
  now = NaN;
  assert.throws(() => ledger.snapshot(), TypeError);
});

test('missing/corrupt storage and repeated initialization never silently start a fresh quota', t => {
  const fixture = database(t);
  assert.throws(() => fixture.open(), { kind: 'budget_storage_error' });
  assert.throws(() => fixture.open({ databasePath: ':memory:', initialize: true }), TypeError);
  writeFileSync(fixture.databasePath, 'not a SQLite budget');
  assert.throws(() => fixture.open(), { kind: 'budget_storage_error' });
  assert.throws(() => fixture.open({ initialize: true }), { kind: 'budget_storage_error' });
});

test('lock and commit errors reject reservations without returning permission or resetting usage', t => {
  const fixture = database(t);
  const ledger = fixture.open({ initialize: true, busyTimeoutMs: 5 });
  ledger.reserve('aliyun');
  const lock = new DatabaseSync(fixture.databasePath);
  try {
    lock.exec('BEGIN IMMEDIATE');
    assert.throws(() => ledger.reserve('aliyun'), { kind: 'budget_storage_error' });
    lock.exec('ROLLBACK');
  } finally { lock.close(); }
  assert.equal(ledger.snapshot().globalMonthlyCents, 1);
  const faulty = fixture.open({ openDatabase(filename) {
    const db = new DatabaseSync(filename);
    return { exec(sql) { if (sql === 'COMMIT') throw new Error('synthetic commit I/O fault'); return db.exec(sql); },
      prepare: sql => db.prepare(sql), close: () => db.close() };
  } });
  assert.throws(() => faulty.reserve('aliyun'), { kind: 'budget_storage_error' });
  assert.equal(ledger.snapshot().globalMonthlyCents, 1);
});

test('budgeted dispatch requires persistent storage, skips disabled providers, reserves before calls and caches before charging', async t => {
  const fixture = database(t);
  let now = NOW;
  const budget = fixture.open({ initialize: true, now: () => now });
  let calls = 0;
  const provider = createProviderAdapter({ name: 'aliyun', enabled: true, transport: async () => {
    calls++;
    assert.equal(fixture.open({ now: () => now }).snapshot().providers.aliyun.dailyCalls, calls);
    return { status: 200, body: JSON.stringify({ pageItems: [{ title: 'synthetic', link: 'https://example.cn', publishedTime: '2026-10-13' }] }) };
  } });
  assert.throws(() => createBudgetedProviderSearch({ providers: [provider], budget: createBudgetLedger() }), TypeError);
  const search = createBudgetedProviderSearch({ providers: [createProviderAdapter({ name: 'tencent' }), provider], budget, now: () => now });
  const first = await search({ query: ' 政策 ', mode: 'strict', timeWindow: 'day' });
  assert.deepEqual(first.attempts.map(x => x.status), ['provider_unconfigured', 'success']);
  const cached = await search({ query: '政策', mode: 'strict', timeWindow: 'day' });
  assert.equal(cached.attempts[1].status, 'cache_hit');
  assert.equal(calls, 1);
  assert.equal(budget.snapshot().globalMonthlyCents, 1);
  now += 3600000;
  await search({ query: '政策', mode: 'strict', timeWindow: 'day' });
  assert.equal(calls, 2);
  assert.equal(budget.snapshot().globalMonthlyCents, 2);
});

test('Tencent safe diagnostic survives budget attempts while failures remain charged and cache hits stay clean', async t => {
  const fixture = database(t);
  const budget = fixture.open({ initialize: true });
  const badProvider = createProviderAdapter({ name: 'tencent', enabled: true, transport: async () => ({ status: 200,
    body: JSON.stringify({ Response: { Version: 'lite', Pages: [JSON.stringify({ title: 'bad record' })] } }) }) });
  const failed = await createBudgetedProviderSearch({ providers: [badProvider], budget, estimateCostCents: () => 3 })({ query: 'one' });
  assert.equal(failed.attempts[0].status, 'invalid_response');
  assert.equal(failed.reserved_cents, 3);
  assert.equal(failed.attempts[0].diagnostic.stage, 'record_validation');
  assert.equal(failed.attempts[0].diagnostic.auth_success, null);
  assert.equal(budget.snapshot().providers.tencent.monthlyCents, 3);
  assert.equal(fixture.open().snapshot().globalMonthlyCents, 3);

  const goodProvider = createProviderAdapter({ name: 'tencent', enabled: true, transport: async () => ({ status: 200,
    body: JSON.stringify({ Response: { Version: 'lite', Pages: [] } }) }) });
  const dispatch = createBudgetedProviderSearch({ providers: [goodProvider], budget, estimateCostCents: () => 3 });
  const first = await dispatch({ query: 'empty' });
  const cached = await dispatch({ query: 'empty' });
  assert.equal(first.attempts[0].diagnostic.stage, 'complete');
  assert.equal(first.attempts[0].diagnostic.auth_success, true);
  assert.equal(cached.attempts[0].status, 'cache_hit');
  assert.equal(cached.reserved_cents, 0);
  assert.equal(Object.hasOwn(cached.attempts[0], 'diagnostic'), false);
  assert.equal(budget.snapshot().providers.tencent.monthlyCents, 6);
});

test('failed and empty dispatch attempts remain charged and storage failure never invokes transport', async t => {
  const fixture = database(t);
  const budget = fixture.open({ initialize: true });
  const providers = [
    createProviderAdapter({ name: 'aliyun', enabled: true, transport: async () => { throw new Error('synthetic transport failure'); } }),
    createProviderAdapter({ name: 'tencent', enabled: true, transport: async () => ({ status: 200, body: JSON.stringify({ Response: { Version: 'lite', Pages: [] } }) }) }),
  ];
  const search = createBudgetedProviderSearch({ providers, budget, now: () => NOW });
  assert.deepEqual((await search('政策')).attempts.map(x => x.status), ['transport_error', 'empty']);
  assert.equal(budget.snapshot().globalMonthlyCents, 4);
  assert.deepEqual((await search('政策')).attempts.map(x => x.status), ['transport_error', 'cache_hit']);
  assert.equal(budget.snapshot().globalMonthlyCents, 5);
  const lock = new DatabaseSync(fixture.databasePath);
  try {
    lock.exec('BEGIN IMMEDIATE');
    const never = createBudgetedProviderSearch({ providers: [createProviderAdapter({ name: 'aliyun', enabled: true, transport: () => assert.fail('storage failure must not dispatch') })], budget });
    await assert.rejects(never('another query'), { kind: 'budget_storage_error' });
    lock.exec('ROLLBACK');
  } finally { lock.close(); }
  assert.equal(budget.snapshot().globalMonthlyCents, 5);
});

const moduleUrl = new URL('./provider-budget.mjs', import.meta.url).href;
function worker(script) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, ['--input-type=module', '-e', script], { stdio: ['ignore', 'pipe', 'pipe'] });
    let output = '';
    let errors = '';
    child.stdout.on('data', chunk => { output += chunk; });
    child.stderr.on('data', chunk => { errors += chunk; });
    child.once('error', reject);
    child.once('exit', code => code === 0 ? resolve(JSON.parse(output)) : reject(new Error(`budget worker exit ${code}: ${errors}`)));
  });
}

test('reopening waits for a short exclusive lock before storage validation', { timeout: 10000 }, async t => {
  const fixture = database(t);
  fixture.open({ initialize: true }).close();
  const child = spawn(process.execPath, ['--input-type=module', '-e', `import {DatabaseSync} from 'node:sqlite';
    const db=new DatabaseSync(${JSON.stringify(fixture.databasePath)});
    db.exec('BEGIN EXCLUSIVE'); process.send('locked');
    setTimeout(()=>{db.exec('COMMIT');db.close();process.disconnect();},250);`], { stdio: ['ignore', 'pipe', 'pipe', 'ipc'] });
  const exited = new Promise((resolve, reject) => {
    child.once('error', reject);
    child.once('exit', code => code === 0 ? resolve() : reject(new Error('lock fixture failed')));
  });
  await new Promise((resolve, reject) => {
    child.once('message', message => message === 'locked' ? resolve() : reject(new Error('lock not acquired')));
    child.once('error', reject);
  });
  try {
    const reopened = fixture.open({ busyTimeoutMs: 1000 });
    assert.equal(reopened.reserve('aliyun').allowed, true);
  } finally { await exited; }
});

test('separate processes compete atomically for daily and global monthly allowance', { timeout: 20000 }, async t => {
  const fixture = database(t);
  fixture.open({ initialize: true }).close();
  const script = `import {createPersistentBudgetLedger} from ${JSON.stringify(moduleUrl)};
    const ledger=createPersistentBudgetLedger({databasePath:${JSON.stringify(fixture.databasePath)},now:()=>${NOW}});
    let allowed=0; for(let i=0;i<8;i++) if(ledger.reserve('aliyun').allowed) allowed++;
    ledger.close(); console.log(JSON.stringify(allowed));`;
  const totals = await Promise.all([worker(script), worker(script), worker(script), worker(script)]);
  assert.equal(totals.reduce((a, b) => a + b, 0), 20);
  assert.equal(fixture.open().snapshot().globalMonthlyCents, 20);
  const globalFixture = database(t);
  globalFixture.open({ initialize: true }).close();
  const contenders = ['aliyun', 'tencent'].map(name => worker(`import {createPersistentBudgetLedger} from ${JSON.stringify(moduleUrl)};
    const ledger=createPersistentBudgetLedger({databasePath:${JSON.stringify(globalFixture.databasePath)},globalMonthlyCents:500,now:()=>${NOW}});
    console.log(JSON.stringify(ledger.reserve('${name}',500).allowed)); ledger.close();`));
  assert.equal((await Promise.all(contenders)).filter(Boolean).length, 1);
  assert.equal(globalFixture.open().snapshot().globalMonthlyCents, 500);
});

test('a process killed after reservation commit cannot recover spent allowance', { timeout: 10000 }, async t => {
  const fixture = database(t);
  fixture.open({ initialize: true }).close();
  const child = spawn(process.execPath, ['--input-type=module', '-e', `import {createPersistentBudgetLedger} from ${JSON.stringify(moduleUrl)};
    const ledger=createPersistentBudgetLedger({databasePath:${JSON.stringify(fixture.databasePath)},now:()=>${NOW}});
    ledger.reserve('tencent'); process.send('committed'); setInterval(()=>{},1000);`], { stdio: ['ignore', 'pipe', 'pipe', 'ipc'] });
  t.after(() => child.kill());
  await new Promise((resolve, reject) => {
    let committed = false;
    child.once('error', reject);
    child.once('message', message => { committed = message === 'committed'; child.kill('SIGKILL'); });
    child.once('exit', () => committed ? resolve() : reject(new Error('worker exited before commit')));
  });
  assert.equal(fixture.open().snapshot().globalMonthlyCents, 3);
});

test('missing daily or monthly counter rows fail closed before any permission escapes', t => {
  for (const table of ['daily_usage', 'monthly_usage']) {
    const fixture = database(t);
    const ledger = fixture.open({ initialize: true });
    for (let i = 0; i < 20; i++) assert.equal(ledger.reserve('aliyun').allowed, true);
    ledger.close();
    const db = new DatabaseSync(fixture.databasePath);
    try { db.exec(`DELETE FROM ${table}`); } finally { db.close(); }
    const reopened = fixture.open();
    assert.throws(() => reopened.reserve('aliyun'), { kind: 'budget_storage_error' });
    assert.throws(() => reopened.reserve('tencent'), { kind: 'budget_storage_error' });
    assert.throws(() => reopened.snapshot(), { kind: 'budget_storage_error' });
  }
});

test('deleted or logically damaged ledgers cannot authorize new reservations', t => {
  const fixture = database(t);
  const ledger = fixture.open({ initialize: true });
  ledger.reserve('aliyun');
  ledger.close();
  unlinkSync(fixture.databasePath);
  assert.throws(() => fixture.open(), { kind: 'budget_storage_error' });
  const damaged = database(t);
  const current = damaged.open({ initialize: true });
  current.reserve('aliyun');
  const db = new DatabaseSync(damaged.databasePath);
  try {
    db.exec('PRAGMA ignore_check_constraints=ON; UPDATE monthly_usage SET cents=-1');
    assert.throws(() => current.reserve('aliyun'), { kind: 'budget_storage_error' });
  } finally { db.close(); }
});
