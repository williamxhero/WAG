#!/usr/bin/env node
import assert from 'node:assert/strict';
import { createProviderAdapter } from '../gateway/provider-adapters.mjs';
import { createBudgetLedger, runOrderedFallback, DEFAULT_GLOBAL_MONTHLY_CENTS, DEFAULT_PROVIDER_LIMITS } from '../gateway/provider-contract.mjs';

const reply = value => ({ status: 200, body: JSON.stringify(value) });
const fixtures = {
  baidu: { references: [{ title: 'synthetic', url: 'https://example.test/a', content: 'offline', date: '2026-12-20' }] },
  aliyun: { pageItems: [{ title: 'synthetic', link: 'https://example.test/a', snippet: 'offline', publishedTime: '2026-12-20' }] },
  tencent: { Response: { Version: 'lite', Pages: [JSON.stringify({ title: 'synthetic', url: 'https://mp.weixin.qq.com/s/a', passage: 'offline', date: '2026-12-20' })] } },
};
const providers = Object.entries(fixtures).map(([name, body]) => createProviderAdapter({
  name, enabled: true, site: name === 'tencent' ? 'mp.weixin.qq.com' : undefined,
  transport: async () => reply(body),
}));
for (const provider of providers) {
  const name = provider.name;
  const isolated = createBudgetLedger();
  const single = await runOrderedFallback({ providers: [provider], budget: isolated, query: `offline-${name}`, estimateCostCents: providerName => providerName === 'baidu' ? 0 : providerName === 'aliyun' ? 1 : 3 });
  assert.equal(single.results.length, 1, `${name} synthetic response must parse`);
  assert.equal(single.attempts.at(-1).status, 'success', `${name} synthetic response must succeed`);
  assert.equal(single.results[0].provider, name, `${name} result must retain provider attribution`);
  assert.equal(single.results[0].date_status, 'claimed', `${name} result date must remain claimed-only`);
  assert.match(single.results[0].url, /^https:\/\//, `${name} result must retain an HTTPS source URL`);
}
const budget = createBudgetLedger({ limits: {
  ...DEFAULT_PROVIDER_LIMITS,
  aliyun: { ...DEFAULT_PROVIDER_LIMITS.aliyun, dailyCalls: 500 },
  tencent: { ...DEFAULT_PROVIDER_LIMITS.tencent, dailyCalls: 166 },
} });
assert.equal(budget.snapshot().globalMonthlyCents, 0);
for (let i = 0; i < 500; i++) assert.equal(budget.reserve('aliyun', 1).allowed, true);
assert.equal(budget.reserve('aliyun', 1).reason, 'budget_exhausted');
assert.equal(budget.snapshot().globalMonthlyCents, 500);
for (let i = 0; i < 166; i++) assert.equal(budget.reserve('tencent', 3).allowed, true);
assert.equal(budget.snapshot().globalMonthlyCents, 998);
assert.equal(budget.reserve('tencent', 3).allowed, false);
assert.equal(DEFAULT_GLOBAL_MONTHLY_CENTS, 1000);
let now = Date.parse('2026-12-31T23:59:59.999Z');
const boundary = createBudgetLedger({ now: () => now });
assert.equal(boundary.reserve('aliyun', 500).allowed, true);
now = Date.parse('2027-01-01T00:00:00Z');
assert.equal(boundary.reserve('aliyun', 500).allowed, true);
assert.equal(boundary.snapshot().month, '2027-01');
console.log(JSON.stringify({ gate: 'provider-contract', providers: 3, offline: true, monthly_upper_bound_cents: 998, skipped: 0 }));
