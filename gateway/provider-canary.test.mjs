import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { mkdtemp, rm, mkdir, copyFile, writeFile, readFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { EventEmitter } from 'node:events';
import { Readable } from 'node:stream';
import { createSearchProviderRuntime } from './provider-routing.mjs';
import { createPersistentBudgetLedger } from './provider-budget.mjs';
import { observeProvider, runProviderCanary } from '../scripts/provider-canary.mjs';
import { summarizeProviderObservations } from './news-quality.mjs';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const script = fileURLToPath(new URL('../scripts/provider-canary.mjs', import.meta.url));
const dummyEnv = { PATH: process.env.PATH, SystemRoot: process.env.SystemRoot };

test('replay the three recorded provider batches and reconcile the E4 batch against ledger deltas', async () => {
  const read = async file => JSON.parse(await readFile(new URL('../docs/' + file, import.meta.url), 'utf8'));
  const report = await read('spec138-provider-e4-hourly-20261229.json');
  const sources = ['spec138-provider-live-observations-20261228.json', 'spec138-provider-live-followup-20261229.json',
    'spec138-provider-e4-live-20261229.json'];
  assert.deepEqual(report.sources, sources.map(name => 'docs/' + name));
  const [first, second, latest] = await Promise.all(sources.map(read));
  assert.equal(report.excluded_legacy_rows, 3);
  for (const row of first.observations.slice(0, 3)) {
    assert.equal(row.schema, undefined);
    assert.equal(row.started_at, undefined);
  }
  const rows = [...first.observations.slice(3), ...second.observations, ...latest.observations];
  assert.deepEqual(summarizeProviderObservations(rows), report.hourly);
  assert.deepEqual(latest.observations.map(row => [row.provider, row.query_id]), [
    ['baidu', 'q008'], ['baidu', 'q026'], ['aliyun', 'q008'], ['aliyun', 'q026'],
  ]);
  const expected = structuredClone(latest.before);
  for (const row of latest.observations) {
    assert.equal(row.attempted_at.slice(0, 10), expected.day);
    assert.equal(row.status, 'success');
    assert.equal(row.e4counts.claimed + row.e4counts.unknown, row.resultcount);
    expected.daily[row.provider]++;
    expected.monthly[row.provider][0]++;
    expected.monthly[row.provider][1] += row.reserved_cents;
  }
  assert.deepEqual(latest.after, expected);
});

test('fixed provider observation goes through the ledger and makes one HTTP attempt with no retry', async t => {
  const root = await mkdtemp(path.join(tmpdir(), 'wag-observe-'));
  const databasePath = path.join(root, 'budget.sqlite');
  const ledger = createPersistentBudgetLedger({ databasePath, initialize: true });
  t.after(() => { ledger.close(); return rm(root, { recursive: true, force: true }); });
  const args = ['--observe', 'tencent', 'q026', '--confirm-send'];
  const env = { WAG_SEARCH_TENCENT_ENABLED: '1', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1',
    TENCENTCLOUD_SECRET_ID: 'dummy-id', TENCENTCLOUD_SECRET_KEY: 'dummy-key' };
  let calls = 0;
  const options = {
    runtimeFactory: deps => createSearchProviderRuntime({ ...deps, databasePath, env }),
    request(url, options, callback) {
      calls++;
      assert.equal(ledger.snapshot().globalMonthlyCents, 3);
      const req = new EventEmitter();
      req.destroy = () => {};
      req.end = payload => {
        assert.equal(JSON.parse(payload).Query, '最新科技新闻');
        const res = Readable.from(['private-body']);
        res.statusCode = 429;
        queueMicrotask(() => callback(res));
      };
      return req;
    },
  };
  for (const invalid of [args.slice(0, 3), [...args, '--query'], ['--observe', 'tencent', 'q041', '--confirm-send']]) {
    assert.equal((await observeProvider(invalid, options)).status, 'invalid_arguments');
  }
  assert.equal(calls, 0);
  const row = await observeProvider(args, options);
  assert.equal(calls, 1);
  assert.equal(row.status, 'rate_limited');
  assert.equal(row.reserved_cents, 3);
  assert.equal(row.response_received, true);
  assert.ok(!/最新科技新闻|dummy|private|weixin/.test(JSON.stringify(row)));
  const [bucket] = summarizeProviderObservations([row]);
  assert.equal(bucket.attempted, 1);
  assert.equal(bucket.rate_limited_rate, 1);
  assert.equal(bucket.captcha_rate, null);
  assert.equal(bucket.p95_ms, row.elapsed_ms);
  assert.equal(bucket.headers.p95_ms, row.headers_ms);
  assert.throws(() => summarizeProviderObservations([row, row]), /duplicate/);
  for (const patch of [{ elapsed_ms: -1 }, { attempted_at: null }, { status: 'cache_hit' }, { response_received: false }]) {
    assert.throws(() => summarizeProviderObservations([{ ...row, ...patch }]), /Invalid/);
  }
});

test('fixed Tencent observation retains only its projected response-shape diagnostic', async t => {
  const root = await mkdtemp(path.join(tmpdir(), 'wag-observe-tencent-diagnostic-'));
  const databasePath = path.join(root, 'budget.sqlite');
  const ledger = createPersistentBudgetLedger({ databasePath, initialize: true });
  t.after(() => { ledger.close(); return rm(root, { recursive: true, force: true }); });
  let calls = 0;
  const row = await observeProvider(['--observe', 'tencent', 'q026', '--confirm-send'], {
    runtimeFactory: deps => createSearchProviderRuntime({ ...deps, databasePath,
      env: { WAG_SEARCH_TENCENT_ENABLED: '1', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1',
        TENCENTCLOUD_SECRET_ID: 'dummy-id', TENCENTCLOUD_SECRET_KEY: 'dummy-key' } }),
    request(url, options, callback) {
      calls++;
      const req = new EventEmitter();
      req.destroy = () => {};
      req.end = () => {
        const res = Readable.from([JSON.stringify({ Response: { Version: 'general', Query: 'private-query',
          RequestId: 'private-request-id' } })]);
        res.statusCode = 200;
        res.headers = {};
        queueMicrotask(() => callback(res));
      };
      return req;
    },
  });
  assert.equal(calls, 1);
  assert.equal(row.status, 'invalid_response');
  assert.equal(row.resultcount, 0);
  assert.equal(row.reserved_cents, 3);
  assert.deepEqual(row.diagnostic, { stage: 'pages_array', auth_success: null, kind: 'invalid_response',
    pages_type: 'undefined', response_keys: ['Version', 'Query', 'RequestId'], query_echo_matches: false });
  assert.doesNotMatch(JSON.stringify(row), /private|dummy|general/);
  assert.equal(summarizeProviderObservations([row])[0].attempted, 1);
});

test('fixed observations count date claims without exposing content or backfilling legacy rows', async () => {
  const row = await observeProvider(['--observe', 'baidu', 'q008', '--confirm-send'], {
    request(url, options, callback) { callback({}); },
    runtimeFactory: deps => ({ close() {}, async dispatch() {
      deps.request(null, {}, () => {});
      return { attempts: [{ status: 'success' }], reserved_cents: 0,
        results: [{ claimed_date: '2026-12-21', title: 'private' }, { claimed_date: ' ' }] };
    } }),
  });
  assert.deepEqual(row.e4counts, { claimed: 1, unknown: 1 });
  assert.doesNotMatch(JSON.stringify(row), /private|claimed_date/);
  const legacy = { ...row, observation_id: 'f70ca229-4553-492a-ae07-a1b530986ea0' };
  delete legacy.e4counts;
  assert.equal(summarizeProviderObservations([legacy])[0].e4counts, undefined);
  const [bucket] = summarizeProviderObservations([row, legacy]);
  assert.equal(bucket.nonempty, 2);
  assert.deepEqual(bucket.e4counts, { observations: 1, claimed: 1, unknown: 1 });
  for (const e4counts of [null, { claimed: 1, unknown: 0 }, { claimed: -1, unknown: 3 },
    { claimed: .5, unknown: 1.5 }, { ...row.e4counts, verified: 1 }]) {
    assert.throws(() => summarizeProviderObservations([{ ...row, e4counts }]), /Invalid/);
  }
  assert.throws(() => summarizeProviderObservations([{ ...row, status: 'cache_hit', attempted_at: null,
    elapsed_ms: null, headers_ms: null, response_received: false }]), /Invalid/);
});

test('offline provider summary distinguishes timeout, empty response and nonempty response across UTC hours', () => {
  const rows = ['timeout', 'success', 'empty'].map((status, index) => ({
    schema: 'wag.provider-observation.v1', provider: 'baidu', query_id: 'q008',
    observation_id: 'f70ca229-4553-492a-ae07-a1b530986ea' + index, status,
    started_at: '2026-12-21T00:59:59.020Z',
    attempted_at: index === 2 ? '2026-12-21T01:00:00.010Z' : '2026-12-21T00:59:59.030Z',
    elapsed_ms: index ? 100 : 5000, headers_ms: index ? 80 : null, response_received: index !== 0,
    resultcount: index === 1 ? 2 : 0, reserved_cents: 0,
  }));
  const [first, second] = summarizeProviderObservations(rows);
  assert.equal(first.success_rate, .5);
  assert.equal(first.responses, 1);
  assert.equal(first.p95_ms, 5000);
  assert.equal(first.headers.p95_ms, 80);
  assert.equal(second.empty, 1);
  assert.equal(second.success_rate, 0);
});

test('offline summary CLI reads disabled provider observations without a gateway token', async t => {
  const root = await mkdtemp(path.join(tmpdir(), 'wag-provider-cli-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const options = { env: dummyEnv, encoding: 'utf8' };
  const disabled = spawnSync(process.execPath, [script, '--observe', 'baidu', 'q008', '--confirm-send'], options);
  assert.equal(disabled.status, 1);
  assert.equal(JSON.parse(disabled.stdout).status, 'provider_unconfigured');
  assert.equal(disabled.stdout.includes('OpenAI'), false);
  const file = path.join(root, 'observation.json');
  await writeFile(file, disabled.stdout);
  const probe = fileURLToPath(new URL('./search-quality-probe.mjs', import.meta.url));
  const summary = spawnSync(process.execPath, [probe, '--provider-supply', file], options);
  assert.equal(summary.status, 0, summary.stderr);
  assert.equal(JSON.parse(summary.stdout)[0].other_not_attempted, 1);
  const plan = path.join(root, 'plan.json');
  const start = JSON.parse(summary.stdout)[0].hour;
  const end = new Date(Date.parse(start) + 7200000).toISOString();
  await writeFile(plan, JSON.stringify({ start, end, series: ['q008', 'q026'].map(query_id => ({ provider: 'baidu', query_id })) }));
  const audit = spawnSync(process.execPath, [probe, '--provider-supply', '--coverage', plan, file], options);
  assert.equal(audit.status, 0, audit.stderr);
  const [disabledQuery, absent] = JSON.parse(audit.stdout).series;
  assert.equal(disabledQuery.no_confirmed_attempt_hours, 1);
  assert.equal(disabledQuery.missing_hours, 1);
  assert.equal(disabledQuery.attempted_hours, 0);
  assert.deepEqual(absent.missing, [{ start, end }]);
  assert.deepEqual(absent.hourly, []);
});

test('cached pages and a retained reservation cannot inflate HTTP success or latency', async () => {
  const rows = [];
  for (const status of ['budget_period_changed', 'cache_hit', 'provider_unconfigured']) {
    rows.push(await observeProvider(['--observe', 'aliyun', 'q008', '--confirm-send'], {
      runtimeFactory: () => ({ close() {}, dispatch: async () => ({
        attempts: [{ status }], results: status === 'cache_hit' ? [{}] : [],
        reserved_cents: status === 'budget_period_changed' ? 1 : 0,
      }) }),
    }));
  }
  assert.equal(rows[0].reserved_cents, 1);
  const [bucket] = summarizeProviderObservations(rows.map(row => ({ ...row, started_at: rows[0].started_at })));
  assert.equal(bucket.attempted, 0);
  assert.equal(bucket.budget_denied, 1);
  assert.equal(bucket.cache_hits, 1);
  assert.equal(bucket.other_not_attempted, 1);
  assert.equal(bucket.success_rate, null);
  assert.equal(bucket.p95_ms, null);
});

test('canary reports missing dependencies and incompatible exports before sending or initializing', async t => {
  const root = await mkdtemp(path.join(tmpdir(), 'wag-canary-preflight-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const deployed = path.join(root, 'scripts', 'provider-canary.mjs');
  const routing = path.join(root, 'runtime', 'gateway', 'provider-routing.mjs');
  await mkdir(path.dirname(deployed));
  await mkdir(path.dirname(routing), { recursive: true });
  await copyFile(script, deployed);
  for (const source of ["import './missing-private-dependency.mjs';", 'export const createSearchProviderRuntime = 42;']) {
    await writeFile(routing, source);
    for (const [provider, args] of [
      ['baidu', ['--provider', 'baidu', '--query', 'private-query', '--confirm-send']],
      [null, ['--initialize-budget', '--confirm-initialize']],
    ]) {
      const child = spawnSync(process.execPath, [deployed, ...args], { env: dummyEnv, encoding: 'utf8' });
      assert.equal(child.status, 1);
      assert.equal(child.stderr, '');
      assert.deepEqual(JSON.parse(child.stdout), { provider, status: 'provider_configuration_error', resultcount: 0,
        e4counts: { claimed: 0, unknown: 0 }, posterior_version: null, spend_cents: 0, budget: null });
    }
  }
});

test('canary executable selects one disabled provider and emits only sanitized diagnostics', () => {
  const child = spawnSync(process.execPath, [script, '--provider', 'baidu', '--query', 'private-query-do-not-print', '--confirm-send'], { env: dummyEnv, encoding: 'utf8' });
  assert.equal(child.stderr, '');
  const result = JSON.parse(child.stdout);
  assert.equal(result.provider, 'baidu');
  assert.equal(result.status, 'provider_unconfigured');
  assert.equal(result.resultcount, 0);
  assert.equal(result.budget, null);
  assert.equal(Object.hasOwn(result, 'diagnostic'), false);
  assert.equal(child.stdout.includes('private-query'), false);
  assert.equal(child.status, 1);
});

test('canary cleanup failures return a safe failure without printing private messages or inventing spend', async t => {
  const args = ['--provider', 'baidu', '--query', 'private-query', '--confirm-send'];
  const source = `export function createSearchProviderRuntime() { return { snapshot: () => null, dispatch: async () => ({ results: [], attempts: [{status: 'empty'}] }), close: () => { throw Error('dummy-private-close-message'); } }; }`;
  const runtimeFactory = () => ({ snapshot: () => null, dispatch: async () => ({ results: [], attempts: [{ status: 'empty' }] }), close: () => { throw Error('dummy-private-close-message'); } });
  const result = await runProviderCanary(args, { runtimeFactory });
  assert.equal(result.status, 'budget_storage_error');
  assert.equal(result.spend_cents, null);
  const root = await mkdtemp(path.join(tmpdir(), 'wag-canary-close-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  await mkdir(path.join(root, 'scripts'));
  await mkdir(path.join(root, 'gateway'));
  await mkdir(path.join(root, 'runtime', 'gateway'), { recursive: true });
  await copyFile(path.join(path.dirname(fileURLToPath(import.meta.url)), 'provider-contract.mjs'), path.join(root, 'gateway', 'provider-contract.mjs'));
  const deployed = path.join(root, 'scripts', 'provider-canary.mjs');
  await copyFile(script, deployed);
  await writeFile(path.join(root, 'runtime', 'gateway', 'provider-routing.mjs'), source);
  const child = spawnSync(process.execPath, [deployed, ...args], { env: dummyEnv, encoding: 'utf8' });
  assert.equal(child.stderr, '');
  assert.equal(child.status, 1);
  assert.equal(JSON.parse(child.stdout).status, 'budget_storage_error');
  assert.equal(/private|Error|stack|\.mjs/.test(child.stdout), false);
});

test('canary drops poisoned diagnostic fields without serializing sentinels', async () => {
  const result = await runProviderCanary(['--provider', 'tencent', '--query', 'private query sentinel', '--confirm-send'], {
    runtimeFactory: () => ({ snapshot: () => null, close() {}, dispatch: async () => ({ results: [], posterior_version: null,
      attempts: [{ status: 'invalid_response', diagnostic: { stage: 'record_validation', auth_success: null,
        page_count: 1, parsed_page_count: 1, record_type: 'object', body: 'private body sentinel', title: 'private title sentinel' } }], provider_budget: null }) }),
  });
  assert.equal(result.status, 'invalid_response');
  assert.equal(Object.hasOwn(result, 'diagnostic'), false);
  assert.equal(JSON.stringify(result).includes('sentinel'), false);
});

test('canary classifies a malformed provider envelope as invalid_response', async () => {
  const result = await runProviderCanary(['--provider', 'baidu', '--query', 'Private query', '--confirm-send'], {
    runtimeFactory: () => ({ close() {}, dispatch: async () => ({ results: {}, attempts: null }) }),
  });
  assert.equal(result.status, 'invalid_response');
  assert.equal(result.resultcount, 0);
  assert.equal(result.spend_cents, null);
});

test('canary checks the release diagnostic contract before dispatching and rejects mixed releases', async t => {
  for (const layout of ['current', 'missing', 'legacy']) {
    const root = await mkdtemp(path.join(tmpdir(), 'wag-canary-layout-'));
    t.after(() => rm(root, { recursive: true, force: true }));
    const scripts = path.join(root, 'scripts');
    const runtime = path.join(root, 'runtime', 'gateway');
    await mkdir(scripts, { recursive: true });
    await mkdir(runtime, { recursive: true });
    const deployed = path.join(scripts, 'provider-canary.mjs');
    await copyFile(script, deployed);
    await writeFile(path.join(runtime, 'provider-routing.mjs'), `export function createSearchProviderRuntime() { return {
      snapshot: () => null, close() {}, dispatch: async () => (process.stderr.write('dispatched'), { results: [], posterior_version: 'lite', provider_budget: null,
        attempts: [{ status: 'empty', diagnostic: { stage: 'complete', auth_success: true, page_count: 0, parsed_page_count: 0, result_count: 0 } }] })
    }; }`);
    if (layout === 'legacy') await writeFile(path.join(runtime, 'provider-contract.mjs'),
      'export function projectProviderDiagnostic() { return null; }');
    if (layout === 'current') await copyFile(path.join(path.dirname(fileURLToPath(import.meta.url)), 'provider-contract.mjs'),
      path.join(runtime, 'provider-contract.mjs'));
    const child = spawnSync(process.execPath, [deployed, '--provider', 'tencent', '--query', 'offline', '--confirm-send'],
      { env: dummyEnv, encoding: 'utf8' });
    assert.equal(child.stderr, layout === 'current' ? 'dispatched' : '');
    assert.equal(child.status, layout === 'current' ? 0 : 1);
    const result = JSON.parse(child.stdout);
    if (layout === 'current') assert.deepEqual(result.diagnostic,
      { stage: 'complete', auth_success: true, page_count: 0, parsed_page_count: 0, result_count: 0 });
    else {
      assert.equal(result.status, 'provider_configuration_error');
      assert.equal(result.spend_cents, 0);
      assert.equal(Object.hasOwn(result, 'diagnostic'), false);
      assert.equal(/Error|stack|\.mjs/.test(child.stdout), false);
    }
  }
});

for (const version of ['lite', 'standard', 'general']) for (const scoped of [false, true]) {
  test(`Tencent ${version} canary selects ${scoped ? 'WeChat' : 'web'} and reserves three cents before its only send`, async t => {
    const root = await mkdtemp(path.join(tmpdir(), 'wag-canary-'));
    const databasePath = path.join(root, 'budget.sqlite');
    const now = () => Date.parse('2026-10-13T12:00:00Z');
    const budget = createPersistentBudgetLedger({ databasePath, initialize: true, now });
    t.after(() => { budget.close(); return rm(root, { recursive: true, force: true }); });
    const calls = [];
    const runtimeFactory = () => createSearchProviderRuntime({ databasePath, now,
      env: { WAG_SEARCH_TENCENT_ENABLED: '1', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1', TENCENTCLOUD_SECRET_ID: 'dummy-id', TENCENTCLOUD_SECRET_KEY: 'dummy-key' },
      request: (url, options, callback) => {
        const req = new EventEmitter();
        req.destroy = () => {};
        req.end = payload => {
          calls.push({ body: JSON.parse(payload), usage: budget.snapshot() });
          // A separate SQLite connection can reserve while the canary waits for its response.
          assert.equal(budget.reserve('aliyun', 1).allowed, true);
          const res = Readable.from([JSON.stringify({ Response: { Version: version, Pages: [JSON.stringify({ title: 'Secret title', url: 'https://mp.weixin.qq.com/s/private', passage: 'Private passage', date: '2026-10-13' })] } })]);
          res.statusCode = 200;
          res.headers = {};
          queueMicrotask(() => callback(res));
        };
        return req;
      } });
    const query = scoped ? 'WeChat Private query' : 'Private query';
    const result = await runProviderCanary(['--provider', 'tencent', '--query', query, '--confirm-send'], { runtimeFactory });
    assert.equal(result.status, 'success');
    assert.equal(result.posterior_version, version);
    assert.deepEqual(result.diagnostic, { stage: 'complete', auth_success: true, page_count: 1, parsed_page_count: 1, result_count: 1 });
    assert.equal(result.resultcount, 1);
    assert.deepEqual(result.e4counts, { claimed: 1, unknown: 0 });
    assert.equal(result.spend_cents, 3);
    assert.equal(result.budget.globalMonthlyCents, 4);
    assert.equal(calls.length, 1);
    assert.deepEqual(calls[0].body, { Query: query, ...(scoped ? { Site: 'mp.weixin.qq.com' } : {}) });
    assert.equal(calls[0].usage.providers.tencent.monthlyCents, 3);
    assert.equal(/Private|Secret|weixin|dummy/.test(JSON.stringify(result)), false);
  });
}

test('explicit ledger initialization is exclusive and zero-network, and never resets an existing ledger', async t => {
  const root = await mkdtemp(path.join(tmpdir(), 'wag-canary-init-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const databasePath = path.join(root, 'budget.sqlite');
  let constructed = 0;
  const runtimeFactory = () => { constructed++; throw new Error('network runtime must not be constructed'); };
  const module = await import('./provider-routing.mjs');
  const initializeBudget = () => module.initializeSearchProviderBudget({ databasePath });
  const result = await runProviderCanary(['--initialize-budget', '--confirm-initialize'], { runtimeFactory, initializeBudget });
  assert.equal(result.status, 'initialized');
  assert.equal(result.spend_cents, 0);
  assert.equal(constructed, 0);
  const budget = createPersistentBudgetLedger({ databasePath });
  assert.equal(budget.reserve('tencent', 3).allowed, true);
  budget.close();
  const refused = await runProviderCanary(['--initialize-budget', '--confirm-initialize'], { runtimeFactory, initializeBudget });
  assert.equal(refused.status, 'budget_storage_error');
  const reopened = createPersistentBudgetLedger({ databasePath });
  assert.equal(reopened.snapshot().providers.tencent.monthlyCents, 3);
  reopened.close();
  assert.equal(constructed, 0);
});

test('invalid canary arguments do not construct a runtime or accept path, credential or endpoint controls', async () => {
  for (const args of [[], ['--provider', 'baidu', '--query', 'x'], ['--provider', 'baidu', '--query', 'x', '--confirm-send', '--endpoint', 'https://evil.example'],
    ['--provider', 'baidu', '--query', 'x', '--confirm-send', '--database-path', '/data/test'], ['--provider', 'baidu', '--query', 'x', '--confirm-send', '--provider', 'aliyun']]) {
    let constructed = 0;
    const result = await runProviderCanary(args, { runtimeFactory: () => { constructed++; throw new Error('should not run'); } });
    assert.equal(result.status, 'invalid_arguments');
    assert.equal(constructed, 0);
  }
});
