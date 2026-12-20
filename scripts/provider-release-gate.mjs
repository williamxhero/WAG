#!/usr/bin/env node
// Deterministic provider contract and budget gate for offline release evaluation.
// Every transport below is an in-memory function. This command must never call a
// network client or read provider credentials.
import { mkdtemp, rm } from 'node:fs/promises';
import assert from 'node:assert/strict';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = process.env.WAG_ROOT ?? path.dirname(here);
const gateway = path.join(root, 'runtime', 'gateway');
const sourceGateway = path.join(root, 'gateway');
const load = name => import(pathToFileURL(path.join(gateway, name)).href).catch(() => import(pathToFileURL(path.join(sourceGateway, name)).href));
const gatewayDir = await load('provider-adapters.mjs');
const budgetDir = await load('provider-budget.mjs');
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
try {
  budget = createPersistentBudgetLedger({ databasePath, initialize: true, now: () => NOW });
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
  process.stdout.write(JSON.stringify({ schema: 'wag.provider-release-gate.v1', status: 'passed', network: 'disabled', tests: 3, skipped: 0, monthly_cents: total }) + '\n');
} catch (error) {
  process.stderr.write(`provider release gate failed: ${error.message}\n`);
  process.exitCode = 1;
} finally {
  budget?.close();
  await rm(temp, { recursive: true, force: true });
}
