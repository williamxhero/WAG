#!/usr/bin/env node
// Deterministic provider contract and budget gate for offline release evaluation.
// Every transport below is an in-memory function. This command must never call a
// network client or read provider credentials.
import { mkdtemp, rm, readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import assert from 'node:assert/strict';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = process.env.WAG_ROOT ?? path.dirname(here);
const gateway = path.join(root, 'runtime', 'gateway');
const sourceGateway = path.join(root, 'gateway');
// Never mask an installed module failure with a checkout copy.
const moduleRoot = existsSync(gateway) ? gateway : sourceGateway;
const load = name => import(pathToFileURL(path.join(moduleRoot, name)).href);
const gatewayDir = await load('provider-adapters.mjs');
const budgetDir = await load('provider-budget.mjs');
const { reconcile, settlementExitCode } = await load('provider-month.mjs');
const { createProviderAdapter } = gatewayDir;
const { createPersistentBudgetLedger, createBudgetedProviderSearch } = budgetDir;

const NOW = Date.parse('2026-12-20T12:00:00Z');
const fixture = {
  baidu: JSON.stringify({ references: [{ title: 'Offline Baidu', url: 'https://example.test/baidu', content: 'fixture', date: '2026-12-20' }] }),
  aliyun: JSON.stringify({ pageItems: [{ title: 'Offline Aliyun', link: 'https://example.test/aliyun', snippet: 'fixture', publishedTime: '2026-12-20' }] }),
  tencent: JSON.stringify({ Response: { Version: 'lite', Pages: [JSON.stringify({ title: 'Offline Tencent', url: 'https://mp.weixin.qq.com/s/fixture', passage: 'fixture', date: '2026-12-20', site: 'mp.weixin.qq.com' })] } }),
};

const temp = await mkdtemp(path.join(os.tmpdir(), 'wag-provider-release-'));
const databasePath = path.join(temp, 'budget.sqlite');
let budget;
let clock = NOW;
const open = options => createPersistentBudgetLedger({ databasePath, now: () => clock, ...options });

async function checkSettlement() {
  const before = await readFile(databasePath);
  const month = '2026-12';
  const hashes = {};
  for (const name of Object.keys(fixture)) {
    const statement = Buffer.from('offline settlement fixture ' + name);
    await writeFile(path.join(temp, name + '.statement'), statement);
    hashes[name] = createHash('sha256').update(statement).digest('hex');
  }
  const settle = () => reconcile(temp, month, { databasePath, now: () => clock });
  async function extract(aliyun, tencent) {
    const rows = ['utc_month,provider,settled_cny_cents,statement_sha256'];
    for (const [name, cents] of Object.entries({ baidu: 0, aliyun, tencent })) {
      rows.push([month, name, cents, hashes[name]].join(','));
    }
    await writeFile(path.join(temp, 'settled.csv'), rows.join('\n'));
    return settle();
  }
  const exact = await extract(500, 500);
  assert.equal(exact.settled_cents, 1000);
  assert.equal(exact.reserved_cents, 1000);
  assert.equal(settlementExitCode(exact), 0);
  assert.equal(exact.next_allocation.applied, false);
  const shifted = await extract(501, 499);
  assert.equal(shifted.settled_cents, 1000);
  assert.equal(shifted.providers.aliyun.within_limit, false);
  assert.equal(shifted.providers.aliyun.covered_by_reservations, false);
  assert.equal(shifted.next_allocation.limits_cents, null);
  assert.equal(settlementExitCode(shifted), 2);
  await rm(path.join(temp, 'baidu.statement'));
  assert.throws(settle, { code: 'ENOENT' });
  assert.deepEqual(await readFile(databasePath), before);
  return { settled_cents: exact.settled_cents, offset_rejected: true, missing_free_statement_rejected: true,
    ledger_unchanged: true };
}

try {
  for (const name of Object.keys(fixture)) {
    const payload = JSON.parse(fixture[name]);
    if (name === 'baidu') payload.error = { code: 'RateLimitExceeded' };
    if (name === 'aliyun') payload.Error = { Code: 'Throttling.User' };
    if (name === 'tencent') payload.Response.Error = { Code: 'RequestLimitExceeded' };
    const body = JSON.stringify(payload);
    const adapter = createProviderAdapter({ name, enabled: true, transport: async () => ({ status: 200, body }) });
    await assert.rejects(adapter.search({ query: 'offline throttle' }), { kind: 'rate_limited' });
  }
  budget = open({ initialize: true });
  const providers = ['baidu', 'aliyun', 'tencent'].map(name => createProviderAdapter({
    name,
    enabled: true,
    site: name === 'tencent' ? 'mp.weixin.qq.com' : null,
    transport: async () => ({ status: 200, body: fixture[name] }),
  }));
  for (const provider of providers) {
    const dispatch = createBudgetedProviderSearch({ providers: [provider], budget, now: () => NOW,
      estimateCostCents: name => ({ baidu: 0, aliyun: 1, tencent: 3 })[name] });
    const result = await dispatch({ query: `offline ${provider.name}`, mode: 'general', timeWindow: null });
    assert.equal(result.results.length, 1, `${provider.name} synthetic response must parse`);
    assert.equal(result.attempts[0]?.status, 'success', `${provider.name} contract must succeed`);
    assert.equal(result.results[0].provider, provider.name, `${provider.name} result must retain attribution`);
    assert.equal(result.results[0].date_status, 'claimed', `${provider.name} date must remain claim-only evidence`);
    assert.match(result.results[0].url, /^https:\/\//, `${provider.name} result must retain an HTTPS URL`);
  }
  const snapshot = budget.snapshot();
  const total = snapshot.globalMonthlyCents;
  if (!Number.isSafeInteger(total) || total > 1000) throw new Error(`monthly budget gate failed: ${total}`);
  const expected = { baidu: 0, aliyun: 1, tencent: 3 };
  for (const [name, cents] of Object.entries(expected)) {
    if (snapshot.providers[name]?.monthlyCents !== cents) throw new Error(`${name} budget accounting failed`);
  }
  const denied = { allowed: false, reason: 'budget_exhausted' };
  assert.throws(() => budget.reserve('baidu', 1), TypeError);
  for (let calls = 1; calls < 50; calls++) assert.equal(budget.reserve('baidu').allowed, true);
  assert.deepEqual(budget.reserve('baidu'), denied);
  assert.equal(budget.reserve('aliyun', 499).allowed, true);
  assert.deepEqual(budget.reserve('aliyun', 1), denied);
  assert.equal(budget.reserve('tencent', 497).allowed, true);
  const exhausted = budget.snapshot();
  assert.equal(exhausted.globalMonthlyCents, 1000);
  assert.deepEqual(budget.reserve('tencent', 3), denied);
  budget.close();
  clock = Date.parse('2026-12-31T23:59:59.999Z');
  budget = open();
  assert.deepEqual(budget.reserve('aliyun', 1), denied);
  assert.deepEqual(budget.reserve('tencent', 3), denied);
  assert.equal(budget.snapshot().globalMonthlyCents, 1000);
  budget.close();

  // The provider ceilings sum to the global ceiling. A lower global limit
  // exercises aggregate refusal while both providers still have headroom.
  clock += 1;
  budget = open({ globalMonthlyCents: 3 });
  const rollover = budget.snapshot();
  assert.equal(rollover.month, '2027-01');
  assert.equal(rollover.globalMonthlyCents, 0);
  assert.equal(Object.keys(rollover.providers).length, 0);
  const december = budget.closedMonth('2026-12');
  assert.equal(december.reserved_cents, 1000);
  assert.equal(december.providers.aliyun.reserved_cents, 500);
  assert.equal(december.providers.tencent.reserved_cents, 500);
  assert.equal(december.providers.baidu.reservations, 50);
  assert.equal(december.providers.baidu.peak_daily_reservations, 50);
  assert.equal(december.providers.baidu.monthly_call_limit, 1500);
  assert.equal(december.providers.baidu.within_call_limits, true);
  assert.equal(budget.reserve('tencent', 3).allowed, true);
  assert.deepEqual(budget.reserve('tencent', 3), denied);
  assert.deepEqual(budget.reserve('aliyun', 1), denied);
  assert.equal(budget.reserve('baidu', 0).allowed, true);
  assert.equal(budget.snapshot().globalMonthlyCents, 3);
  const settlement = await checkSettlement();
  process.stdout.write(JSON.stringify({ schema: 'wag.provider-release-gate.v1', status: 'passed', network: 'disabled',
    tests: 3, skipped: 0, monthly_cents: total, settlement, budget_checks: { exhausted_cents: exhausted.globalMonthlyCents,
      reopened_exhausted: true, rollover_month: rollover.month, aggregate_limit_cents: 3 } }) + '\n');
} catch (error) {
  process.stderr.write(`provider release gate failed: ${error.message}\n`);
  process.exitCode = 1;
} finally {
  budget?.close();
  await rm(temp, { recursive: true, force: true });
}
