import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { mkdtemp, rm, mkdir, copyFile, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { EventEmitter } from 'node:events';
import { Readable } from 'node:stream';
import { createSearchProviderRuntime } from './provider-routing.mjs';
import { createPersistentBudgetLedger } from './provider-budget.mjs';
import { runProviderCanary } from '../scripts/provider-canary.mjs';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const script = fileURLToPath(new URL('../scripts/provider-canary.mjs', import.meta.url));
const dummyEnv = { PATH: process.env.PATH, SystemRoot: process.env.SystemRoot };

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

for (const version of ['standard', 'general']) {
  test(`Tencent ${version} canary keeps the fixed site and reserves three cents before its only send`, async t => {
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
    const result = await runProviderCanary(['--provider', 'tencent', '--query', 'Private query', '--confirm-send'], { runtimeFactory });
    assert.equal(result.status, 'success');
    assert.equal(result.posterior_version, version);
    assert.deepEqual(result.diagnostic, { stage: 'complete', auth_success: true, page_count: 1, parsed_page_count: 1, result_count: 1 });
    assert.equal(result.resultcount, 1);
    assert.deepEqual(result.e4counts, { claimed: 1, unknown: 0 });
    assert.equal(result.spend_cents, 3);
    assert.equal(result.budget.globalMonthlyCents, 4);
    assert.equal(calls.length, 1);
    assert.deepEqual(calls[0].body, { Query: 'Private query', Site: 'mp.weixin.qq.com' });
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
