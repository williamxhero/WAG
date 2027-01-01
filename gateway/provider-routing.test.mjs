import assert from 'node:assert/strict';
import test from 'node:test';
import { extractPageEvidence } from './evidence-metadata.mjs';
import { JSDOM } from 'jsdom';
import { publisherFingerprint } from './spec82-reprint-fusion.mjs';
import { publicationDateCoverage, searchSearxng } from './search.mjs';
import { createProviderRouting, createSearchProviderRuntime, loadProviderCredentials } from './provider-routing.mjs';
import { createPersistentBudgetLedger } from './provider-budget.mjs';
import { createProviderAdapter } from './provider-adapters.mjs';
import { createProviderHttpTransport } from './provider-http-transport.mjs';
import { EventEmitter } from 'node:events';
import { Readable } from 'node:stream';
import { DatabaseSync } from 'node:sqlite';
import { mkdtemp, rm, writeFile, chmod, mkdir, link, symlink } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';

const NOW = Date.parse('2026-10-13T12:00:00Z');
const recall = [{ title: 'Publisher report', url: 'https://publisher.example/articles/report', content: 'A substantive publisher report.', publishedDate: '2026-10-13T10:00:00Z', engine: 'fixture' }];
const fetchRecall = async () => ({ ok: true, json: async () => ({ results: recall }) });

test('provider throttling allows independent fallback but prevents replay of the query', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const baidu = createProviderAdapter({ name: 'baidu', enabled: true,
    transport: async () => ({ status: 429, body: '{}' }) });
  const router = createProviderRouting({ now: () => NOW, budget, providers: [baidu,
    providerFixture('aliyun', budget, calls, ['https://publisher.example/article/1'])] });
  const result = await router.search({ input: { query: 'report', time_range: 'day' },
    results: [], strict: true, verifyPage: publisherPage });
  assert.deepEqual(result.provider_attempts.map(item => item.status), ['rate_limited', 'success']);
  assert.equal(result.results.length, 1);
  assert.equal(result.retryable, false);
  assert.equal(result.degraded, true);
  assert.equal(budget.snapshot().globalMonthlyCents, 1);
});

test('shared ledger failures stop fallback while a local quota still permits the next provider', async t => {
  for (const reason of ['budget_period_changed', 'budget_clock_invalid', 'budget_clock_regression', 'budget_storage_error', 'budget_exhausted']) {
    const { budget } = await ledgerFixture(t);
    const calls = [];
    const reservations = [];
    const router = createProviderRouting({ now: () => NOW,
      providers: ['baidu', 'aliyun'].map(name => providerFixture(name, budget, calls, [])),
      budget: { ...budget, reserve(name, ...args) {
        reservations.push(name);
        if (name !== 'baidu') return budget.reserve(name, ...args);
        if (reason === 'budget_storage_error') throw Object.assign(new Error(), { kind: reason });
        return { allowed: false, reason };
      } },
    });
    const result = await router.search({ input: { query: 'report', time_range: 'day' },
      results: recall, strict: true, verifyPage: publisherPage });
    const local = reason === 'budget_exhausted';
    assert.deepEqual(reservations, local ? ['baidu', 'aliyun'] : ['baidu'], reason);
    assert.equal(calls.length, local ? 1 : 0);
    assert.equal(result.provider_attempts[0].status, reason);
    assert.equal(result.results.length, 1);
    assert.equal(result.degraded, local ? undefined : true);
    assert.equal(result.retryable, local ? undefined : false);
  }
});

test('WeChat intent recognizes exact hosts and keywords without matching lookalike URLs', async () => {
  const router = createProviderRouting({ now: () => NOW });
  const attempts = async (query, options = {}) => (await router.search({
    input: { query, wechat_intent: false }, results: recall, ...options,
  })).provider_attempts.map(item => item.provider);
  for (const query of ['公众号报告', '微信文章', 'WeChat', 'site:mp.weixin.qq.com report', 'https://mp.weixin.qq.com/s/report']) {
    assert.deepEqual(await attempts(query), ['tencent'], query);
  }
  for (const query of ['mp.weixin.qq.com.example.org', 'https://example.org/mp.weixin.qq.com', 'xmp.weixin.qq.com']) {
    assert.deepEqual(await attempts(query), [], query);
  }
  const input = { query: 'report', wechat_intent: true };
  assert.deepEqual(await attempts('', { input, candidateOnly: true }), []);
  assert.deepEqual((await router.search({ input, results: recall })).provider_attempts,
    [{ provider: 'tencent', status: 'provider_unconfigured' }]);
});

test('Tencent runtime preserves only projected diagnostics and leaves E4 results unverified', async t => {
  const { budget, databasePath } = await ledgerFixture(t);
  let sends = 0;
  const runtime = createSearchProviderRuntime({ env: { WAG_SEARCH_TENCENT_ENABLED: '1', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1',
    TENCENTCLOUD_SECRET_ID: 'dummy-id', TENCENTCLOUD_SECRET_KEY: 'dummy-key' }, databasePath, now: () => NOW,
    request: (url, options, callback) => {
      const req = new EventEmitter();
      req.destroy = () => {};
      req.end = () => {
        sends++;
        assert.equal(budget.snapshot().providers.tencent.monthlyCents, sends * 3);
        const res = Readable.from([JSON.stringify({ Response: { Version: 'lite', Pages: [
          JSON.stringify({ title: 'Off-site', url: 'https://example.test/a' }),
          ...(sends === 1 ? [JSON.stringify({ title: 'Synthetic', url: 'https://mp.weixin.qq.com/s/a', date: '2026-10-13' })] : []),
        ] } })]);
        res.statusCode = 200;
        res.headers = {};
        queueMicrotask(() => callback(res));
      };
      return req;
    } });
  try {
    const scoped = { provider: 'tencent', query: 'synthetic', wechat_intent: true };
    const result = await runtime.dispatch(scoped);
    assert.equal(result.attempts[0].status, 'success');
    assert.deepEqual(result.attempts[0].diagnostic, { stage: 'complete', auth_success: true, page_count: 2, parsed_page_count: 2, result_count: 1 });
    assert.deepEqual(result.results.map(row => row.url), ['https://mp.weixin.qq.com/s/a']);
    assert.equal(result.posterior_version, 'lite');
    assert.equal(result.results[0].date_status, 'claimed');
    assert.equal(budget.snapshot().providers.tencent.monthlyCents, 3);
    const hit = await runtime.dispatch(scoped);
    assert.equal(hit.attempts[0].status, 'cache_hit');
    assert.deepEqual(hit.results.map(row => row.url), ['https://mp.weixin.qq.com/s/a']);
    assert.equal(Object.hasOwn(hit.attempts[0], 'diagnostic'), false);
    const other = { provider: 'tencent', query: 'WeChat off-site only' };
    const empty = await runtime.dispatch(other);
    assert.equal(empty.attempts[0].status, 'empty');
    assert.equal(empty.attempts[0].diagnostic.result_count, 0);
    assert.deepEqual(empty.results, []);
    const cached = await runtime.dispatch(other);
    assert.equal(cached.attempts[0].status, 'cache_hit');
    assert.deepEqual(cached.results, []);
    assert.equal(sends, 2);
    assert.equal(budget.snapshot().providers.tencent.monthlyCents, 6);
    const web = await runtime.dispatch({ provider: 'tencent', query: scoped.query });
    assert.equal(web.attempts[0].status, 'success');
    assert.deepEqual(web.results.map(row => row.url), ['https://example.test/a']);
    assert.deepEqual((await runtime.dispatch(scoped)).results, hit.results);
    assert.equal(sends, 3);
    assert.equal(budget.snapshot().providers.tencent.monthlyCents, 9);
  } finally { runtime.close(); }
});

test('provider runtime uses explicit environment controls and ignores obsolete WSA credentials', async () => {
  const runtime = createSearchProviderRuntime({ env: { WAG_SEARCH_BAIDU_ENABLED: '1', APPBUILDER_API_KEY: 'dummy-key', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1', TENCENTCLOUD_WSA_APIKEY: 'obsolete' }, databasePath: path.join(tmpdir(), 'missing-provider-budget.sqlite') });
  assert.equal(runtime.active, true);
  assert.equal(runtime.evidencePolicy, 'spec78_legacy');
  runtime.close();
});

test('invalid typed provider controls fail closed with a configuration diagnostic before ledger access', async () => {
  for (const controls of [{ WAG_SEARCH_PAGE_MAX_CANDIDATES: '21' }, { WAG_SEARCH_PAGE_TIMEOUT_MS: '10001' }, { WAG_SEARCH_BAIDU_ENABLED: 'yes' }, { WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: 'true' }, { WAG_SEARCH_EVIDENCE_POLICY: 'invalid' }]) {
    const runtime = createSearchProviderRuntime({ env: { WAG_SEARCH_BAIDU_ENABLED: '1', APPBUILDER_API_KEY: 'dummy-key', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1', ...controls },
      databasePath: path.join(tmpdir(), 'definitely-missing-controls.sqlite'), secretPath: path.join(tmpdir(), 'never-read-controls.env') });
    try {
      assert.equal((await runtime.dispatch({ provider: 'baidu', query: 'report' })).attempts[0].status, 'provider_configuration_error');
      assert.equal(runtime.snapshot(), null);
    } finally { runtime.close(); }
  }
});

test('runtime loads only missing allowlisted credentials from a private nonexecuting dummy file', async t => {
  const { budget, databasePath } = await ledgerFixture(t);
  const secretPath = path.join(path.dirname(databasePath), 'dummy-providers.env');
  await writeFile(secretPath, 'APPBUILDER_API_KEY="dummy-file-key"\nIQS_API_KEY=dummy-iqs\nWAG_SEARCH_TENCENT_ENABLED=1\nTENCENTCLOUD_WSA_APIKEY=unused\n', { mode: 0o600 });
  const calls = [];
  const request = (url, options, callback) => {
    const req = new EventEmitter();
    req.destroy = () => {};
    req.end = () => {
      calls.push(options.headers.Authorization);
      const res = Readable.from(['{"references":[]}']);
      res.statusCode = 200;
      res.headers = {};
      queueMicrotask(() => callback(res));
    };
    return req;
  };
  const runtime = createSearchProviderRuntime({ env: { WAG_SEARCH_BAIDU_ENABLED: '1', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1' }, databasePath, secretPath, now: () => NOW, request });
  try {
    const result = await runtime.dispatch({ provider: 'baidu', query: 'synthetic' });
    assert.equal(result.attempts[0].status, 'empty');
    assert.deepEqual(calls, ['Bearer dummy-file-key']);
    assert.equal((await runtime.dispatch({ provider: 'tencent', query: 'synthetic' })).attempts[0].status, 'provider_unconfigured');
    assert.equal(budget.snapshot().providers.baidu.dailyCalls, 1);
  } finally { runtime.close(); }
});

test('private dummy credential loader bounds and rejects malformed, expanded, oversized and multiply-linked files', async t => {
  const root = await mkdtemp(path.join(tmpdir(), 'wag-secrets-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const parent = path.join(root, 'secrets');
  await mkdir(parent, { mode: 0o750 });
  const filename = path.join(parent, 'dummy.env');
  await writeFile(filename, 'APPBUILDER_API_KEY=dummy\n', { mode: 0o600 });
  assert.equal(loadProviderCredentials(filename).APPBUILDER_API_KEY, 'dummy', 'Linux 0750 parent and 0600 file are supported');
  for (const text of ['APPBUILDER_API_KEY=first\nAPPBUILDER_API_KEY=second\n', 'APPBUILDER_API_KEY=$(command)\n', 'export APPBUILDER_API_KEY=dummy\n', 'APPBUILDER_API_KEY="missing\n', 'APPBUILDER_API_KEY=' + 'x'.repeat(17000)]) {
    await writeFile(filename, text);
    assert.throws(() => loadProviderCredentials(filename));
  }
  await writeFile(filename, 'APPBUILDER_API_KEY=dummy\n');
  const alias = path.join(parent, 'alias.env');
  await link(filename, alias);
  assert.throws(() => loadProviderCredentials(filename));
  await rm(alias);
  if (process.platform !== 'win32') {
    for (const mode of [0o777, 0o770, 0o702]) {
      await chmod(parent, mode);
      assert.throws(() => loadProviderCredentials(filename));
    }
    await chmod(parent, 0o750);
    await chmod(filename, 0o640);
    assert.throws(() => loadProviderCredentials(filename));
    await chmod(filename, 0o600);
    await symlink(filename, alias);
    assert.throws(() => loadProviderCredentials(alias));
  } else t.diagnostic('Unix mode/owner/symlink branches require the final Linux CI run; parser and hardlink rejection ran locally.');
});

test('explicit environment credentials take precedence and disabled providers never require a secret file', async t => {
  const { databasePath } = await ledgerFixture(t);
  const secretPath = path.join(path.dirname(databasePath), 'missing-secrets.env');
  for (const env of [{}, { WAG_SEARCH_BAIDU_ENABLED: '1', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1', APPBUILDER_API_KEY: 'dummy-explicit' }]) {
    const runtime = createSearchProviderRuntime({ env, databasePath, secretPath, now: () => NOW });
    try { assert.equal(runtime.active ? runtime.snapshot()?.globalMonthlyCents : null, runtime.active ? 0 : null); }
    finally { runtime.close(); }
  }
});

test('enabled providers serve empty legacy recall without switching the global evidence policy or reading pages', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const router = createProviderRouting({ now: () => NOW, providers: [providerFixture('baidu', budget, calls, [recall[0].url])], budget, estimateCostCents: () => 0 });
  const result = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report' },
    fetchImpl: async () => ({ ok: true, json: async () => ({ results: [] }) }), now: () => NOW, providerRouting: { active: true, search: input => router.search(input) },
    verifyPage: () => { throw new Error('ordinary legacy search must not read pages'); } });
  assert.equal(result.results.length, 1);
  assert.equal(result.evidence_policy, 'spec78_legacy');
  assert.equal(result.results[0].policy, 'spec78_legacy');
  assert.equal(result.results[0].state, 'claimed');
  assert.equal(result.page_verification.read_attempts, 0);
  assert.equal(calls.length, 1);
});

test('page-only verified news honors source selection and reports honest verification and result counts', async () => {
  let reads = 0;
  const read = candidate => { reads++; return publisherPage(candidate); };
  const options = { baseUrl: 'http://searxng.test', fetchImpl: fetchRecall, now: () => NOW, evidencePolicy: 'spec82_page_only', verifyPage: read };
  const feeds = await searchSearxng({ ...options, input: { query: 'report', news_mode: 'verified', news_source: 'feeds' } });
  assert.deepEqual(feeds.results, [], 'SearXNG recall is not a configured feed source');
  assert.equal(reads, 0);
  assert.equal(feeds.news_verification.source_failures[0].code, 'catalog_empty');
  const page = await searchSearxng({ ...options, input: { query: 'report', news_mode: 'verified' } });
  assert.equal(page.results.length, 1);
  assert.equal(page.number_of_results, 1);
  assert.equal(page.news_verification.verified_count, 1);
  assert.equal(page.news_verification.distinct_publishers, 1);
  assert.equal(page.news_verification.status, 'partial');
  assert.equal(page.news_verification.render, 'never');
  assert.equal(page.results[0].news_evidence.status, 'verified');
});

test('hybrid PAGE routing counts GDELT overlap once per source and reads each URL once', async () => {
  const seen = [];
  const extra = 'https://publisher.example/extra';
  const shared = 'https://publisher.example/shared';
  const result = await searchSearxng({ baseUrl: 'http://searxng.test', now: () => NOW,
    input: { query: 'report', news_mode: 'verified', news_source: 'hybrid' }, evidencePolicy: 'spec82_page_only',
    fetchImpl: async () => Response.json({ results: [...recall, { ...recall[0], url: shared }] }),
    discoverGdelt: async () => ({ candidates: [{ url: extra }, { url: extra }, { url: shared }] }),
    verifyPage: candidate => { seen.push(candidate.url); return publisherPage(candidate); } });
  assert.deepEqual(seen, [recall[0].url, shared, extra]);
  assert.deepEqual(result.results.find(item => item.url === shared).providers, ['searxng', 'gdelt']);
  assert.deepEqual(result.results.find(item => item.url === extra).providers, ['gdelt']);
});

test('SPEC82 strict search rejects search/API dates without publisher PAGE proof', async () => {
  let reads = 0;
  const result = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report', time_range: 'day' },
    fetchImpl: fetchRecall, now: () => NOW, timeWindowStrict: true, evidencePolicy: 'spec82_page_only',
    verifyPage: async candidate => {
      reads++;
      return extractPageEvidence('<article>Undated report</article>', candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true });
    } });
  assert.deepEqual(result.results, [], 'E4 search dates cannot leak into strict results');
  assert.equal(reads, 1);
  assert.equal(result.evidence_policy, 'spec82_page_only');
  assert.equal(result.page_verification.verified_count, 0);
});

async function ledgerFixture(t) {
  const root = await mkdtemp(path.join(tmpdir(), 'wag-routing-'));
  const databasePath = path.join(root, 'budget.sqlite');
  const budget = createPersistentBudgetLedger({ databasePath, initialize: true, now: () => NOW });
  t.after(() => { budget.close(); return rm(root, { recursive: true, force: true }); });
  return { budget, databasePath };
}

function providerFixture(name, budget, calls, urls, { delayMs = 0, onSend } = {}) {
  const transport = createProviderHttpTransport({ name, credentials: { apiKey: 'dummy-key' }, now: () => NOW,
    tariff: name === 'baidu' ? { confirmed: true, freeQuotaOnly: true } : { confirmed: true, version: 'CNLiteBasic', costCents: 1 },
    request: (url, options, callback) => {
      const request = new EventEmitter();
      request.destroy = () => {};
      request.end = payload => {
        calls.push({ name, body: JSON.parse(payload), usage: budget.snapshot() });
        const done = onSend?.();
        const items = urls.map(url => ({ title: 'Publisher report', url, link: url, content: 'Report', snippet: 'Report', date: '2026-10-13T10:00:00Z', publishedTime: '2026-10-13T10:00:00Z' }));
        const response = Readable.from([JSON.stringify(name === 'baidu' ? { references: items } : { pageItems: items })]);
        response.statusCode = 200;
        response.headers = {};
        const reply = () => { done?.(); callback(response); };
        if (delayMs) setTimeout(reply, delayMs); else queueMicrotask(reply);
      };
      return request;
    } });
  return createProviderAdapter({ name, transport, enabled: true });
}

const publisherPage = (candidate, finalUrl = candidate.url, redirectValidated = false) => {
  if (typeof finalUrl !== 'string') finalUrl = candidate.url;
  return { ...extractPageEvidence('<meta property="article:published_time" content="2026-10-13T10:00:00Z"><article>Publisher report</article>', finalUrl, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true }),
    requested_url: candidate.url, final_url: finalUrl, redirect_validated: redirectValidated };
};

test('RRF interleaves specialty recall and gives one vote per source to a shared URL', async t => {
  const { databasePath } = await ledgerFixture(t);
  const shared = 'https://mp.weixin.qq.com/s/shared';
  const specialty = 'https://mp.weixin.qq.com/s/specialty';
  const free = Array.from({ length: 10 }, (_, i) => ({ ...recall[0],
    url: i === 9 ? shared : `https://publisher.example/free/${i}` }));
  const runtime = createSearchProviderRuntime({ databasePath, now: () => NOW,
    env: { WAG_SEARCH_TENCENT_ENABLED: '1', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1',
      TENCENTCLOUD_SECRET_ID: 'dummy-id', TENCENTCLOUD_SECRET_KEY: 'dummy-key' },
    request: (url, options, callback) => {
      const req = new EventEmitter();
      req.destroy = () => {};
      req.end = () => {
        const Pages = [specialty, specialty, shared].map(url => JSON.stringify({ title: 'Article', url }));
        const res = Readable.from([JSON.stringify({ Response: { Version: 'lite', Pages } })]);
        res.statusCode = 200;
        res.headers = {};
        queueMicrotask(() => callback(res));
      };
      return req;
    } });
  const result = await runtime.search({ input: { query: 'report', wechat_intent: true }, results: free })
    .finally(() => runtime.close());
  assert.deepEqual(result.results.slice(0, 4).map(item => item.url), [shared, free[0].url, specialty, free[1].url]);
  assert.deepEqual(result.results[0].providers, ['searxng', 'tencent']);
  assert.equal(result.results.length, 11);
  assert.equal(result.provider_budget.providers.tencent.monthlyCents, 3);
});

test('redirect aliases do not multiply RRF votes or reorder results by read completion', async () => {
  const results = ['first', 'alias-a', 'alias-b', 'last'].map(name => ({ ...recall[0],
    url: 'https://publisher.example/' + name }));
  const final = 'https://publisher.example/final';
  let unblock;
  const first = new Promise(resolve => { unblock = resolve; });
  const router = createProviderRouting({ now: () => NOW });
  const response = await router.search({ input: { query: 'report' }, results, strict: true,
    verifyPage: async candidate => {
      if (candidate.url === results[0].url) await first;
      if (candidate.url === results[3].url) unblock();
      return candidate.url.includes('alias') ? publisherPage(candidate, final, true) : publisherPage(candidate);
    } });
  assert.deepEqual(response.results.map(item => item.url), [results[0].url, final, results[3].url]);
  assert.deepEqual(response.results[1].requested_urls, [results[1].url, results[2].url]);
});

test('strict searches use the earliest bound publisher date across reprints, including cached pages', async () => {
  const html = '<article><h1>城市轨道交通建设计划正式发布</h1><p>市交通部门公布城际铁路项目的首轮站点安排，建设范围包括老城与新区之间的通勤走廊。项目说明同时列出了施工阶段、换乘方案以及后续公开征求意见的时间。</p></article>';
  const fingerprint = publisherFingerprint(new JSDOM(html).window.document);
  assert.ok(fingerprint);
  assert.equal(publisherFingerprint(new JSDOM(html + html).window.document), null);
  const results = ['copy', 'original', 'independent'].map(name => ({ ...recall[0], url: 'https://' + name + '.example/news' }));
  for (const [date, visible] of [['2026-10-09T00:00:00Z', false], ['2026-10-13', false], ['2026-10-13T09:00:00Z', true]]) {
    const router = createProviderRouting({ now: () => NOW });
    let reads = 0;
    const search = () => router.search({ input: { query: 'report', time_range: 'day', news_mode: 'verified' },
      results, strict: true, verifyPage: candidate => {
        reads++;
        if (candidate.url === results[2].url) return publisherPage(candidate);
        const value = candidate.url === results[1].url ? date : '2026-10-13T10:00:00Z';
        return { ...extractPageEvidence('<meta name="pubdate" content="' + value + '">', candidate.url, {},
          new Date(NOW).toISOString(), { chinesePublicationDates: true }), fingerprint };
      } });
    for (let i = 0; i < 2; i++) {
      const response = await search();
      assert.deepEqual(response.results.map(item => item.url), results.slice(visible ? 1 : 2).map(item => item.url));
      assert.equal(response.news_verification.distinct_publishers, visible ? 2 : 1);
      assert.ok(!JSON.stringify(response).includes(fingerprint.body));
      if (visible) {
        const first = response.results[0];
        assert.equal(publicationDateCoverage([first]).page_verified, 1);
        assert.equal(first.cluster_representative, true);
        assert.equal(first.spec82_evidence.reprint_count, 1);
        assert.equal(first.spec82_evidence.evidence_url, results[1].url);
        assert.equal(first.published_at, '2026-10-13T09:00:00.000Z');
      }
    }
    assert.equal(reads, 3);
  }
});

test('reviewed HTTPS tiers weight PAGE results without filtering or creating date proof', async t => {
  const env = { WAG_SEARCH_EVIDENCE_POLICY: 'spec82_page_only',
    WAG_SEARCH_SOURCE_TIERS: 'official.example:T1,press.example:T2,market.example:T3,platform.example:T4,portal.example:T5' };
  const runtime = createSearchProviderRuntime({ env, now: () => NOW });
  t.after(() => runtime.close());
  const results = ['portal', 'platform', 'market', 'press', 'official'].map(name =>
    ({ ...recall[0], url: 'https://' + name + '.example/report' }));
  const input = { query: 'report' };
  const response = await runtime.search({ input, results });
  assert.deepEqual(response.results.map(item => item.spec82_evidence.source_tier), ['T1', 'T2', 'T3', 'T4', 'T5']);
  assert.ok(response.results.every(item => item.state !== 'verified'));
  assert.equal(response.page_verification.read_attempts, 0);
  const redirected = await runtime.search({ input, results: [results[4]], strict: true,
    verifyPage: candidate => publisherPage(candidate, results[0].url, true) });
  assert.equal(redirected.results[0].spec82_evidence.source_tier, 'T5');
  assert.equal(redirected.results[0].state, 'verified');
  const unknown = ['http://official.example/', 'https://official.example:8443/', 'https://sub.official.example/',
    'https://official.example.other/', 'https://official.example@other.example/', 'https://official.example./'];
  const neutral = await runtime.search({ input, results: unknown.map(url => ({ ...recall[0], url })) });
  assert.deepEqual(neutral.results.map(item => item.url), unknown);
  assert.ok(neutral.results.every(item => !Object.hasOwn(item.spec82_evidence, 'source_tier')));
  const legacy = await runtime.search({ input, results, evidencePolicy: 'spec78_legacy' });
  assert.deepEqual(legacy.results.map(item => item.url), results.map(item => item.url));
});

test('tier controls reject ambiguous or malformed host mappings before startup', () => {
  for (const value of ['', 'press.example:T1,press.example:T2', '*.example:T5', 'press.example:T6',
    '127.0.0.1:T1', 'press..example:T3', 'press.example:443:T1', '-host.example:T1']) {
    assert.throws(() => createSearchProviderRuntime({ env: { WAG_SEARCH_EVIDENCE_POLICY: 'spec82_page_only',
      WAG_SEARCH_SOURCE_TIERS: value } }), /invalid search source tiers/);
  }
  assert.throws(() => createSearchProviderRuntime({ env: { WAG_SEARCH_SOURCE_TIERS: 'press.example:T1' } }),
    /invalid search source tiers/);
});

test('strict page proof is bound to the requested URL unless the trusted reader records a validated redirect', async () => {
  const mismatched = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report', time_range: 'day' },
    fetchImpl: fetchRecall, now: () => NOW, timeWindowStrict: true, evidencePolicy: 'spec82_page_only',
    verifyPage: candidate => publisherPage(candidate, 'https://other.example/unrelated') });
  assert.deepEqual(mismatched.results, []);
  assert.equal(mismatched.page_verification.verified_count, 0);
  const redirected = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report', time_range: 'day' },
    fetchImpl: fetchRecall, now: () => NOW, timeWindowStrict: true, evidencePolicy: 'spec82_page_only',
    verifyPage: candidate => publisherPage(candidate, 'https://publisher.example/final-report', true) });
  assert.equal(redirected.results.length, 1);
  assert.equal(redirected.results[0].final_url, 'https://publisher.example/final-report');
  assert.equal(redirected.results[0].spec82_evidence.evidence_url, 'https://publisher.example/final-report');
});

test('unbound embedded article dates and mismatched canonical identities cannot verify or suppress fallback', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const router = createProviderRouting({ now: () => NOW, budget, estimateCostCents: name => name === 'baidu' ? 0 : 1,
    providers: [providerFixture('baidu', budget, calls, ['https://publisher.example/baidu-own']),
      providerFixture('aliyun', budget, calls, ['https://publisher.example/ali-own'])] });
  const variants = [{ url: 'https://publisher.example/other' }, { '@id': 'https://publisher.example/other#article' },
    { mainEntityOfPage: { '@id': 'https://publisher.example/other' } }];
  const candidates = variants.map((identity, index) => ({ ...recall[0], url: `https://publisher.example/current-${index}` }));
  const result = await router.search({ input: { query: 'identity report', time_range: 'day' }, results: candidates, strict: true,
    verifyPage: candidate => {
      const index = candidates.findIndex(item => item.url === candidate.url);
      if (index < 0) return publisherPage(candidate);
      const entity = { '@type': 'NewsArticle', ...variants[index], datePublished: '2026-10-13T10:00:00Z' };
      return extractPageEvidence(`<script type="application/ld+json">${JSON.stringify(entity)}</script><article>Undated current report</article>`,
        candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true });
    } });
  assert.deepEqual(result.results.map(item => item.url).sort(), ['https://publisher.example/ali-own', 'https://publisher.example/baidu-own']);
  assert.deepEqual(calls.map(item => item.name), ['baidu', 'aliyun']);
  assert.equal(result.page_verification.verified_count, 2);
  const canonical = await createProviderRouting({ now: () => NOW }).search({ input: { query: 'canonical report', time_range: 'day' }, results: recall, strict: true,
    verifyPage: candidate => extractPageEvidence('<link rel="canonical" href="https://publisher.example/other"><meta property="article:published_time" content="2026-10-13T10:00:00Z">',
      candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true }) });
  assert.deepEqual(canonical.results, []);
});

test('three validated redirect aliases count one final article and ordinary fallback continues', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const baidu = providerFixture('baidu', budget, calls, ['https://publisher.example/extra']);
  const router = createProviderRouting({ now: () => NOW, providers: [baidu], budget, estimateCostCents: () => 0 });
  const aliases = Array.from({ length: 3 }, (_, index) => ({ ...recall[0], url: `https://publisher.example/alias/${index}` }));
  const result = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report', time_range: 'day' },
    fetchImpl: async () => ({ ok: true, json: async () => ({ results: aliases }) }), now: () => NOW,
    timeWindowStrict: true, evidencePolicy: 'spec82_page_only', providerRouting: router,
    verifyPage: candidate => publisherPage(candidate, candidate.url.includes('/alias/') ? 'https://publisher.example/final' : candidate.url, true) });
  assert.equal(calls.length, 1, 'one final publisher article does not satisfy strict three');
  assert.equal(result.page_verification.verified_count, 2);
  assert.equal(result.results.length, 2);
  const final = result.results.find(item => item.url === 'https://publisher.example/final');
  assert.equal(final.final_url, final.spec82_evidence.evidence_url);
  assert.equal(final.requested_urls.length, 3);
  assert.ok(result.page_verification.read_attempts <= 20);
});

test('strict small recall fuses Baidu then Ali with durable reserve-before-send and canonical caches', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const baidu = providerFixture('baidu', budget, calls, ['https://publisher.example/articles/baidu']);
  const aliyun = providerFixture('aliyun', budget, calls, ['https://publisher.example/articles/ali', recall[0].url]);
  const router = createProviderRouting({ now: () => NOW, providers: [baidu, aliyun], budget, estimateCostCents: name => name === 'baidu' ? 0 : 1 });
  const search = () => searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report', time_range: 'day' }, fetchImpl: fetchRecall,
    now: () => NOW, timeWindowStrict: true, evidencePolicy: 'spec82_page_only', providerRouting: router, verifyPage: publisherPage });
  const result = await search();
  assert.equal(result.results.length, 3);
  assert.deepEqual(calls.map(item => item.name), ['baidu', 'aliyun']);
  assert.equal(calls[0].usage.providers.baidu.dailyCalls, 1);
  assert.equal(calls[1].usage.providers.aliyun.monthlyCents, 1);
  assert.ok(result.results.every(item => item.state === 'verified' && ['E1', 'E2'].includes(item.date_level)));
  assert.deepEqual(result.results[0].providers, ['searxng', 'aliyun']);
  const cached = await search();
  assert.equal(calls.length, 2, 'canonical cache hits must not charge or send again');
  assert.deepEqual(cached.provider_attempts.map(item => item.status), ['cache_hit', 'cache_hit']);
  assert.equal(budget.snapshot().globalMonthlyCents, 1);
});

test('strict fallback spends available reads on configured providers even for WeChat queries', async t => {
  for (const name of ['baidu', 'aliyun']) {
    const { budget } = await ledgerFixture(t);
    const calls = [];
    const urls = [1, 2, 3].map(i => `https://publisher.example/${name}/${i}`);
    const router = createProviderRouting({ providers: [providerFixture(name, budget, calls, urls)], budget, now: () => NOW });
    const result = await router.search({
      input: { query: '微信文章 report', time_range: 'day', news_max_reads: 3 },
      results: [], strict: true, verifyPage: publisherPage,
    });
    assert.deepEqual(calls.map(call => call.name), [name]);
    assert.deepEqual(result.results.map(item => item.url), urls);
    assert.equal(result.page_verification.read_attempts, 3);
  }
});

test('one strict read goes to free recall first, then the first usable fallback if recall is empty', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const providers = ['baidu', 'aliyun'].map(name =>
    providerFixture(name, budget, calls, [`https://publisher.example/${name}`]));
  const router = createProviderRouting({ providers, budget, now: () => NOW });
  const search = (results, news_max_reads) => router.search({
    input: { query: 'report', time_range: 'day', news_max_reads },
    results, strict: true, verifyPage: publisherPage,
  });
  assert.equal((await search([], 0)).page_verification.read_attempts, 0);
  assert.deepEqual((await search(recall, 1)).results.map(item => item.url), [recall[0].url]);
  assert.equal(calls.length, 0);
  assert.deepEqual((await search([], 1)).results.map(item => item.url), ['https://publisher.example/baidu']);
  assert.deepEqual(calls.map(call => call.name), ['baidu']);
  assert.equal(budget.snapshot().globalMonthlyCents, 0);
});

test('strict free recall uses the requested PAGE budget when no fallback can add candidates', async () => {
  const free = Array.from({ length: 10 }, (_, index) => ({ ...recall[0], url: `https://publisher.example/free/${index}` }));
  const reads = [];
  const result = await createProviderRouting({ now: () => NOW }).search({
    input: { query: 'report', time_range: 'day', news_max_reads: 8 }, results: free, strict: true,
    verifyPage: candidate => {
      reads.push(candidate.url);
      return candidate.url === free[6].url ? publisherPage(candidate)
        : extractPageEvidence('<article>Undated free report</article>', candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true });
    },
  });
  assert.deepEqual(reads, free.slice(0, 8).map(item => item.url));
  assert.deepEqual(result.results.map(item => item.url), [free[6].url]);
  assert.equal(result.page_verification.read_attempts, 8);
  assert.deepEqual(result.provider_attempts.map(item => item.status), ['provider_unconfigured', 'provider_unconfigured']);
});

test('cached recall leaves the strict PAGE read budget available for later candidates', async () => {
  const router = createProviderRouting({ now: () => NOW });
  const free = Array.from({ length: 10 }, (_, index) => ({ ...recall[0], url: `https://publisher.example/free/${index}` }));
  const reads = [];
  const search = () => router.search({ input: { query: 'report', time_range: 'day', news_max_reads: 8 }, results: free, strict: true,
    verifyPage: candidate => {
      reads.push(candidate.url);
      return candidate.url === free[8].url ? publisherPage(candidate)
        : extractPageEvidence('<article>Undated free report</article>', candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true });
    },
  });
  const cold = await search();
  assert.equal(cold.page_verification.candidate_count, free.length);
  assert.equal(cold.page_verification.read_attempts, 8);
  assert.deepEqual(cold.results, []);
  const warm = await search();
  assert.equal(warm.page_verification.read_attempts, 2);
  assert.deepEqual(reads, free.map(item => item.url));
  assert.deepEqual(warm.results.map(item => item.url), [free[8].url]);
});

test('long E4-only free recall leaves bounded publisher-read shares for real provider candidates', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const free = Array.from({ length: 20 }, (_, index) => ({ ...recall[0], url: `https://publisher.example/free/${index}` }));
  const baidu = providerFixture('baidu', budget, calls, ['https://publisher.example/paid/a', free[0].url]);
  const aliyun = providerFixture('aliyun', budget, calls, ['https://publisher.example/paid/b', 'https://publisher.example/paid/c', 'https://publisher.example/paid/a']);
  const router = createProviderRouting({ now: () => NOW, providers: [baidu, aliyun], budget, estimateCostCents: name => name === 'baidu' ? 0 : 1 });
  const reads = [];
  const result = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report', time_range: 'day' },
    fetchImpl: async () => ({ ok: true, json: async () => ({ results: free }) }), now: () => NOW,
    timeWindowStrict: true, evidencePolicy: 'spec82_page_only', providerRouting: router, verifyPage: candidate => {
      reads.push(candidate.url);
      return candidate.url.includes('/paid/') ? publisherPage(candidate)
        : extractPageEvidence('<article>Undated free report</article>', candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true });
    } });
  assert.equal(result.results.length, 3, 'valid fallback must not be discarded after charging');
  assert.deepEqual(calls.map(item => item.name), ['baidu', 'aliyun']);
  assert.ok(reads.length <= 20);
  assert.equal(new Set(reads).size, reads.length, 'URL duplicates use one publisher read');
  assert.deepEqual(result.results.find(item => item.url.endsWith('/paid/a')).providers, ['baidu', 'aliyun']);
});

function pageWorkFixture(t, startMs = 0) {
  let clock = startMs;
  const timers = [];
  const pageWork = {
    now: () => clock,
    setTimeout(callback, delayMs) {
      const timer = { callback, delayMs, at: clock, canceled: false, fired: false };
      timers.push(timer);
      return timer;
    },
    clearTimeout(timer) { timer.canceled = true; },
  };
  t.after(() => { for (const timer of timers) pageWork.clearTimeout(timer); });
  return { pageWork, timers, advanceTo: value => { clock = value; }, fire(timer) {
    assert.equal(timer.canceled || timer.fired, false, 'only a pending PAGE timer can fire');
    timer.fired = true;
    timer.callback();
  } };
}

async function pendingPageFixture(t, startMs) {
  let closeLedger;
  // Pending work must settle before the ledger closes, including on assertion failure.
  const { budget } = await ledgerFixture({ after: cleanup => { closeLedger = cleanup; } });
  const calls = [];
  const timing = pageWorkFixture(t, startMs);
  const router = createProviderRouting({ now: () => NOW, budget, pageTimeoutMs: 30,
    estimateCostCents: name => name === 'baidu' ? 0 : 1,
    providers: [providerFixture('baidu', budget, calls, ['https://publisher.example/paid/a']),
      providerFixture('aliyun', budget, calls, ['https://publisher.example/paid/b'])] }, { pageWork: timing.pageWork });
  const before = budget.snapshot();
  const urls = [];
  const release = [];
  let active = 0;
  let maximum = 0;
  let aborted = 0;
  let entered;
  const twoEntered = new Promise(resolve => { entered = resolve; });
  const controller = new AbortController();
  const operation = router.search({ input: { query: 'controlled report', time_range: 'day' }, strict: true,
    signal: controller.signal, deadlineAt: performance.now() + 30000,
    results: Array.from({ length: 6 }, (_, index) => ({ ...recall[0], url: `https://publisher.example/pending/${index}` })),
    verifyPage: (candidate, { signal }) => {
      urls.push(candidate.url);
      active++;
      maximum = Math.max(maximum, active);
      // Erroneously admitted fallback completes immediately so the RED cannot hang.
      if (candidate.url.includes('/paid/')) { active--; return publisherPage(candidate); }
      return new Promise((resolve, reject) => {
        const abort = () => { active--; aborted++; reject(new Error('offline abort')); };
        signal.addEventListener('abort', abort, { once: true });
        release.push(() => { signal.removeEventListener('abort', abort); active--; resolve(publisherPage(candidate)); });
        if (urls.length === 2) entered();
      });
    } });
  t.after(async () => {
    try {
      controller.abort();
      await operation;
      t.diagnostic(JSON.stringify({ fixture_cleanup: true, reads: urls.length, active, maximum, aborted,
        provider_calls: calls.length, budget_equal: JSON.stringify(budget.snapshot()) === JSON.stringify(before),
        timers: timing.timers.length, canceled_timers: timing.timers.filter(timer => timer.canceled).length }));
    } finally {
      await closeLedger();
      t.diagnostic(JSON.stringify({ ledger_closed: true, temp_resources_removed: true }));
    }
  });
  await twoEntered;
  t.diagnostic(JSON.stringify({ clock_start: timing.timers[0].at, delay_ms: timing.timers[0].delayMs,
    reads: urls.length, active, maximum, aborted, provider_calls: calls.length }));
  return { router, budget, before, calls, timing, operation, release, observation: () => ({
    reads: urls.length, urls, active, maximum, aborted, provider_calls: calls.length,
    sends: calls, before_budget: before, after_budget: budget.snapshot(),
    page_timers: timing.timers.map(({ delayMs, canceled, fired }) => ({ delayMs, canceled, fired })),
  }) };
}

async function timerStopControl(t, elapsedMs, startMs) {
  const fixture = await pendingPageFixture(t, startMs);
  const { timing, operation, before } = fixture;
  assert.equal(timing.timers[0].delayMs, 30);
  timing.advanceTo(timing.timers[0].at + elapsedMs);
  timing.fire(timing.timers[0]);
  const result = await operation;
  const observed = fixture.observation();
  t.diagnostic(JSON.stringify({ control_elapsed_ms: elapsedMs, ...observed, page_verification: result.page_verification,
    attempts: result.provider_attempts, results: result.results }));
  assert.deepEqual({ reads: observed.reads, provider_calls: observed.provider_calls, budget: observed.after_budget },
    { reads: 2, provider_calls: 0, budget: before }, 'PAGE stop forbids new reads, sends and reservations');
  assert.equal(observed.maximum, 2);
  assert.equal(observed.active, 0);
  assert.equal(observed.aborted, 2);
  assert.equal(result.page_verification.read_attempts, 2);
  assert.deepEqual(result.results, []);
  assert.deepEqual(result.provider_attempts, [{ provider: 'baidu', status: 'verification_budget_exhausted' },
    { provider: 'aliyun', status: 'verification_budget_exhausted' }]);
  assert.equal(timing.timers.length, 1, 'stopped search never begins another PAGE batch');
  assert.ok(timing.timers.every(timer => timer.canceled));
  return fixture;
}

test('PAGE timer stop is sticky with residual elapsed budget', async t => {
  await timerStopControl(t, 29);
});

test('PAGE timer stop with elapsed budget exhausted remains closed', async t => {
  await timerStopControl(t, 31);
});

test('PAGE deadline polling stops pending work without timer delivery', async t => {
  const fixture = await pendingPageFixture(t);
  const { timing, release, operation, before } = fixture;
  timing.advanceTo(timing.timers[0].at + 31);
  release[0]();
  const result = await operation;
  const observed = fixture.observation();
  t.diagnostic(JSON.stringify({ deadline_polling: true, ...observed, page_verification: result.page_verification }));
  assert.equal(observed.reads, 2);
  assert.equal(observed.maximum, 2);
  assert.equal(observed.active, 0);
  assert.equal(observed.aborted, 1);
  assert.equal(observed.provider_calls, 0);
  assert.deepEqual(observed.after_budget, before);
  assert.deepEqual(result.results, [], 'late publisher proof is unusable');
  assert.equal(result.page_verification.read_attempts, 2);
  assert.ok(result.page_verification.read_failures.every(item => item.error_kind === 'timeout'));
  assert.deepEqual(result.provider_attempts, [{ provider: 'baidu', status: 'verification_budget_exhausted' },
    { provider: 'aliyun', status: 'verification_budget_exhausted' }]);
  assert.equal(timing.timers.length, 1);
  assert.equal(timing.timers[0].fired, false);
  assert.equal(timing.timers[0].canceled, true);
});

test('ordinary PAGE completion leaves fallback and current publisher proof available', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const timing = pageWorkFixture(t);
  const router = createProviderRouting({ now: () => NOW, budget, pageTimeoutMs: 30,
    estimateCostCents: name => name === 'baidu' ? 0 : 1,
    providers: [providerFixture('baidu', budget, calls, ['https://publisher.example/paid/a']),
      providerFixture('aliyun', budget, calls, ['https://publisher.example/paid/b'])] }, { pageWork: timing.pageWork });
  let reads = 0;
  const candidates = [recall[0], ...['mismatch', 'stale', 'undated'].map(name => ({ ...recall[0], url: `https://publisher.example/${name}` }))];
  const search = () => router.search({ input: { query: 'ordinary report', time_range: 'day' }, strict: true,
    deadlineAt: performance.now() + 30000, results: candidates, verifyPage: candidate => {
      reads++;
      if (candidate.url.endsWith('/mismatch')) return publisherPage(candidate, 'https://other.example/unrelated');
      if (candidate.url.endsWith('/stale')) return extractPageEvidence('<meta property="article:published_time" content="2026-10-10T10:00:00Z">',
        candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true });
      if (candidate.url.endsWith('/undated')) return extractPageEvidence('<article>Undated report</article>',
        candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true });
      if (candidate.url.endsWith('/paid/a')) return extractPageEvidence('<time itemprop="datePublished" datetime="2026-10-13T10:00:00Z">Published</time>',
        candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true });
      return publisherPage(candidate);
    } });
  const result = await search();
  assert.deepEqual(calls.map(item => item.name), ['baidu', 'aliyun']);
  assert.equal(calls[0].usage.providers.baidu.dailyCalls, 1);
  assert.equal(calls[1].usage.providers.aliyun.monthlyCents, 1);
  assert.deepEqual(result.results.map(item => item.url), [recall[0].url, 'https://publisher.example/paid/a', 'https://publisher.example/paid/b']);
  assert.deepEqual(result.results.map(item => item.date_level), ['E1', 'E2', 'E1']);
  assert.ok(result.results.every(item => item.state === 'verified' && item.published_at === '2026-10-13T10:00:00.000Z' &&
    item.spec82_evidence.evidence_url === item.url));
  assert.equal(result.page_verification.binding_failures[0].code, 'page_identity_mismatch');
  assert.equal(result.page_verification.read_attempts, 6);
  assert.equal(timing.timers.length, 3, 'ordinary completion permits subsequent PAGE batches');
  const beforeCache = budget.snapshot();
  const cached = await search();
  assert.equal(reads, 7, 'only the rejected identity is reread; bound PAGE evidence uses cache');
  assert.equal(cached.page_verification.read_attempts, 1);
  assert.equal(calls.length, 2, 'canonical cache hit does not resend');
  assert.deepEqual(cached.provider_attempts.map(item => item.status), ['cache_hit', 'cache_hit']);
  assert.deepEqual(budget.snapshot(), beforeCache);
  assert.ok(timing.timers.every(timer => timer.canceled && !timer.fired));
});

test('PAGE exhaustion does not stop a later search on the same router', async t => {
  const fixture = await timerStopControl(t, 29);
  const { router, calls, budget } = fixture;
  const result = await router.search({ input: { query: 'later report', time_range: 'day' }, strict: true,
    deadlineAt: performance.now() + 30000, results: recall, verifyPage: publisherPage });
  assert.equal(result.results.length, 3);
  assert.equal(result.page_verification.read_attempts, 3);
  assert.ok(result.results.every(item => item.state === 'verified' && ['E1', 'E2'].includes(item.date_level)));
  assert.deepEqual(calls.map(item => item.name), ['baidu', 'aliyun']);
  assert.equal(budget.snapshot().providers.baidu.dailyCalls, 1);
  assert.equal(budget.snapshot().providers.aliyun.monthlyCents, 1);
});

test('PAGE construction dependencies require a complete trio and never control provider dispatch clocks', async t => {
  assert.equal(typeof createProviderRouting().search, 'function');
  assert.equal(typeof createProviderRouting({}, {}).search, 'function');
  for (const pageWork of [undefined, null, {}, { now: () => 0 }, { now: () => 0, setTimeout },
    { now: 0, setTimeout, clearTimeout }, { now: () => 0, setTimeout: null, clearTimeout },
    { now: () => 0, setTimeout, clearTimeout: false }]) {
    assert.throws(() => createProviderRouting({}, { pageWork }), TypeError);
  }
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const unexpected = () => { throw new Error('PAGE seam must not run during provider dispatch'); };
  const router = createProviderRouting({ now: () => NOW, budget, estimateCostCents: () => 0,
    providers: [providerFixture('baidu', budget, calls, [recall[0].url])] },
  { pageWork: { now: unexpected, setTimeout: unexpected, clearTimeout: unexpected } });
  assert.equal((await router.dispatch({ provider: 'baidu', query: 'native clock' })).attempts[0].status, 'success');
  assert.equal((await router.dispatch({ provider: 'baidu', query: 'overdue', deadlineAt: performance.now() - 1 })).attempts[0].status, 'timeout');
  assert.equal(calls.length, 1);
  assert.equal(budget.snapshot().providers.baidu.dailyCalls, 1);
});

test('overdue PAGE deadline stops microtask-queued reads before delayed abort timers run', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const router = createProviderRouting({ now: () => NOW, providers: [providerFixture('baidu', budget, calls, ['https://publisher.example/paid'])],
    budget, estimateCostCents: () => 0, pageTimeoutMs: 20 });
  let reads = 0;
  let ready;
  let resolveFirst;
  const twoStarted = new Promise(resolve => { ready = resolve; });
  const operation = router.search({ input: { query: 'report', time_range: 'day' }, strict: true,
    results: Array.from({ length: 6 }, (_, index) => ({ ...recall[0], url: `https://publisher.example/overdue/${index}` })),
    verifyPage: (candidate, { signal }) => new Promise((resolve, reject) => {
      reads++;
      if (reads === 1) resolveFirst = () => resolve(publisherPage(candidate));
      if (reads === 2) ready();
      signal.addEventListener('abort', () => reject(new Error('offline abort')), { once: true });
    }) });
  await twoStarted;
  const until = performance.now() + 50;
  while (performance.now() < until) { /* Deliberately delay timer delivery, not the absolute deadline. */ }
  resolveFirst();
  const result = await operation;
  assert.equal(reads, 2, 'overdue deadline must be checked before another read is queued');
  assert.deepEqual(result.results, [], 'proof completing after the deadline is unusable');
  assert.equal(calls.length, 0, 'overdue PAGE work must not admit provider spending');
});

test('page work uses concurrency two and cancellation stops queued reads and unusable paid fallback', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const baidu = providerFixture('baidu', budget, calls, ['https://publisher.example/paid/a']);
  const timeout = 500;
  const router = createProviderRouting({ now: () => NOW, providers: [baidu], budget, estimateCostCents: () => 0, pageTimeoutMs: timeout });
  // Deliver the page alarm just before its absolute deadline while both reads are
  // active. An elapsed-time subtraction must not reopen the abandoned page budget.
  const realSetTimeout = globalThis.setTimeout;
  let expireReadBudget;
  t.mock.method(globalThis, 'setTimeout', (callback, delay, ...args) => {
    if (Math.abs(delay - timeout) < 0.01 && !expireReadBudget) {
      expireReadBudget = callback;
      return realSetTimeout(callback, 60_000, ...args);
    }
    return realSetTimeout(callback, delay, ...args);
  });
  let active = 0;
  let maximum = 0;
  let reads = 0;
  let aborted = 0;
  const many = Array.from({ length: 20 }, (_, index) => ({ ...recall[0], url: `https://publisher.example/slow/${index}` }));
  const result = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report', time_range: 'day' },
    fetchImpl: async () => ({ ok: true, json: async () => ({ results: many }) }), now: () => NOW, signal: new AbortController().signal,
    timeWindowStrict: true, evidencePolicy: 'spec82_page_only', providerRouting: router, verifyPage: (_candidate, { signal }) => {
      reads++;
      active++;
      maximum = Math.max(maximum, active);
      if (reads === 2) {
        assert.equal(typeof expireReadBudget, 'function');
        queueMicrotask(expireReadBudget);
      }
      return new Promise((_, reject) => {
        signal.addEventListener('abort', () => { active--; aborted++; reject(new Error('offline abort')); }, { once: true });
      });
    } });
  assert.equal(maximum, 2);
  assert.equal(reads, 2, 'deadline stops queued publisher reads');
  assert.equal(aborted, 2);
  assert.deepEqual(result.results, []);
  assert.equal(calls.length, 0, 'do not charge providers after verification time is exhausted');
  assert.ok(result.provider_attempts.some(item => item.status === 'verification_budget_exhausted'));
  assert.equal(budget.snapshot().providers.baidu, undefined);
});

test('one absolute search deadline includes free recall and clips the remaining publisher work', async () => {
  const started = Date.now();
  let aborted = 0;
  const result = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report', time_range: 'day' },
    evidencePolicy: 'spec82_page_only', timeWindowStrict: true, now: () => NOW, searchTimeoutMs: 100,
    fetchImpl: async () => { await new Promise(resolve => setTimeout(resolve, 60)); return { ok: true, json: async () => ({ results: recall }) }; },
    verifyPage: (candidate, { signal }) => new Promise((resolve, reject) => {
      const timer = setTimeout(() => resolve(publisherPage(candidate)), 200);
      signal.addEventListener('abort', () => { aborted++; clearTimeout(timer); reject(new Error('fixture abort')); }, { once: true });
    }) });
  assert.equal(aborted, 1);
  assert.deepEqual(result.results, []);
  assert.ok(Date.now() - started < 220, 'publisher work cannot receive a fresh deadline after free recall');
});

test('elapsed caller deadline prevents queued provider reservation and send without waiting for abort delivery', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  let sent;
  const firstSent = new Promise(resolve => { sent = resolve; });
  const router = createProviderRouting({ now: () => NOW, budget, estimateCostCents: () => 0,
    providers: [providerFixture('baidu', budget, calls, [recall[0].url], { delayMs: 100, onSend: () => sent() })] });
  const first = router.dispatch({ provider: 'baidu', query: 'first' });
  await firstSent;
  const controller = new AbortController();
  const queued = router.dispatch({ provider: 'baidu', query: 'overdue', signal: controller.signal, deadlineAt: performance.now() + 20 });
  const until = performance.now() + 50;
  while (performance.now() < until) { /* Delay timer delivery while the send stays queued. */ }
  await first;
  const result = await queued;
  assert.equal(result.attempts[0].status, 'timeout');
  assert.equal(calls.length, 1);
  assert.equal(budget.snapshot().providers.baidu.dailyCalls, 1);
  assert.equal(controller.signal.aborted, false);
});

test('concurrent searches serialize provider sends and single-flight identical canonical dispatches', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  let active = 0;
  let maximum = 0;
  const baidu = providerFixture('baidu', budget, calls, ['https://publisher.example/article'], { delayMs: 20,
    onSend: () => { active++; maximum = Math.max(maximum, active); return () => { active--; }; } });
  const router = createProviderRouting({ now: () => NOW, providers: [baidu], budget, estimateCostCents: () => 0 });
  const search = query => router.search({ input: { query }, results: [], strict: false });
  await Promise.all([search('first'), search('second'), search('  first  ')]);
  assert.equal(maximum, 1, 'all provider sends in the router instance are serial');
  assert.equal(calls.length, 2, 'identical canonical requests share their pending dispatch');
  assert.equal(budget.snapshot().providers.baidu.dailyCalls, 2);
});

test('a blocked provider transaction honors expiry before charging and again before sending', async t => {
  for (const phase of ['BEGIN IMMEDIATE', 'COMMIT']) {
    const { databasePath, budget } = await ledgerFixture(t);
    let deadlineAt;
    const blocked = createPersistentBudgetLedger({ databasePath, now: () => NOW, openDatabase(filename) {
      const db = new DatabaseSync(filename);
      return { prepare: sql => db.prepare(sql), close: () => db.close(), exec(sql) {
        db.exec(sql);
        if (sql === phase && deadlineAt) {
          while (performance.now() <= deadlineAt) { /* Simulate blocking SQLite while timers cannot run. */ }
        }
      } };
    } });
    const calls = [];
    const router = createProviderRouting({ now: () => NOW, budget: blocked,
      providers: [providerFixture('aliyun', budget, calls, [])] });
    deadlineAt = performance.now() + 100;
    const result = await router.dispatch({ provider: 'aliyun', query: phase, deadlineAt }).finally(() => blocked.close());
    assert.equal(calls.length, 0, phase);
    assert.equal(result.attempts[0].status, 'timeout');
    assert.equal(budget.snapshot().globalMonthlyCents, phase === 'COMMIT' ? 1 : 0);
    assert.equal(result.reserved_cents, phase === 'COMMIT' ? 1 : 0);
  }
});

test('identical paid dispatches share results but attribute the reservation once', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  const router = createProviderRouting({ now: () => NOW, budget,
    providers: [providerFixture('aliyun', budget, calls, [recall[0].url])] });
  const dispatch = query => router.dispatch({ provider: 'aliyun', query });
  const pair = await Promise.all([dispatch('example'), dispatch(' example ')]);
  assert.equal(calls.length, 1);
  assert.equal(pair[0].results.length, 1);
  assert.deepEqual(pair[0].results, pair[1].results);
  assert.deepEqual(pair.map(r => r.reserved_cents), [1, 0]);
  assert.equal((await dispatch('example')).reserved_cents, 0);
  assert.equal(budget.snapshot().globalMonthlyCents, 1);
});

test('a short paid waiter times out independently while the shared request stays live', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  let release;
  const held = new Promise(resolve => { release = resolve; });
  const adapter = createProviderAdapter({ name: 'aliyun', enabled: true, transport: async () => {
    calls.push('send');
    await held;
    return { status: 200, body: '{"pageItems":[]}' };
  } });
  const router = createProviderRouting({ now: () => NOW, budget, providers: [adapter] });
  const input = { provider: 'aliyun', query: 'shared' };
  const first = router.dispatch({ ...input, deadlineAt: performance.now() + 100 });
  const second = router.dispatch(input);
  const guard = setTimeout(release, 1500);
  try {
    const expired = await first;
    assert.equal(expired.attempts[0].status, 'timeout');
    assert.equal(expired.provider_budget, null);
    assert.equal(expired.reserved_cents, 1);
    release();
    const live = await second;
    assert.equal(live.attempts[0].status, 'empty');
    assert.equal(live.reserved_cents, 0);
    assert.equal(calls.length, 1);
    assert.equal(budget.snapshot().globalMonthlyCents, 1);
  } finally { clearTimeout(guard); release(); }
});

test('a response after the last deadline cannot populate the paid cache before timers run', async t => {
  const { budget } = await ledgerFixture(t);
  const calls = [];
  let clock = performance.now();
  t.mock.method(performance, 'now', () => clock);
  const deadlineAt = clock + 100;
  const adapter = createProviderAdapter({ name: 'aliyun', enabled: true, transport: () => {
    calls.push('send');
    // Cross the caller deadline inside transport, after reservation and before timer delivery.
    if (calls.length === 1) clock = deadlineAt + 1;
    return { status: 200, body: '{"pageItems":[]}' };
  } });
  const router = createProviderRouting({ now: () => NOW, budget, providers: [adapter] });
  const input = { provider: 'aliyun', query: 'late' };
  const expired = await router.dispatch({ ...input, deadlineAt });
  assert.equal(calls.length, 1);
  assert.equal(expired.attempts[0].status, 'timeout');
  assert.equal(expired.reserved_cents, 1);
  assert.equal((await router.dispatch(input)).attempts[0].status, 'empty');
  assert.equal((await router.dispatch(input)).attempts[0].status, 'cache_hit');
  assert.equal(calls.length, 2);
  assert.equal(budget.snapshot().globalMonthlyCents, 2);
});

test('a new waiter before timer delivery cannot revive an expired response', async t => {
  const { budget } = await ledgerFixture(t);
  const input = { provider: 'aliyun', query: 'retry-before-timer' };
  let retry;
  let sends = 0;
  const deadlineAt = performance.now() + 100;
  const adapter = createProviderAdapter({ name: 'aliyun', enabled: true, transport: () => {
    if (++sends === 1) {
      while (performance.now() <= deadlineAt) { /* Delay timeout callbacks. */ }
      queueMicrotask(() => { retry = router.dispatch(input); });
    }
    return { status: 200, body: '{"pageItems":[]}' };
  } });
  const router = createProviderRouting({ now: () => NOW, budget, providers: [adapter] });
  const expired = await router.dispatch({ ...input, deadlineAt });
  assert.equal(expired.attempts[0].status, 'timeout');
  assert.equal((await retry).reserved_cents, 1);
  assert.equal((await router.dispatch(input)).attempts[0].status, 'cache_hit');
  assert.equal(sends, 2);
  assert.equal(budget.snapshot().globalMonthlyCents, 2);
});

test('an immediate retry queues behind a timed-out transport without inheriting its timeout', async t => {
  const { budget } = await ledgerFixture(t);
  let release;
  const held = new Promise(resolve => { release = resolve; });
  let sends = 0;
  const adapter = createProviderAdapter({ name: 'aliyun', enabled: true, transport: async () => {
    if (++sends === 1) await held;
    return { status: 200, body: '{"pageItems":[]}' };
  } });
  const router = createProviderRouting({ now: () => NOW, budget, providers: [adapter] });
  const input = { provider: 'aliyun', query: 'retry' };
  const guard = setTimeout(release, 1500);
  try {
    const expired = await router.dispatch({ ...input, deadlineAt: performance.now() + 100 });
    assert.equal(expired.attempts[0].status, 'timeout');
    const retry = router.dispatch(input);
    assert.equal(sends, 1);
    release();
    assert.equal((await retry).attempts[0].status, 'empty');
    assert.equal(sends, 2);
    assert.equal(budget.snapshot().globalMonthlyCents, 2);
  } finally { clearTimeout(guard); release(); }
});

test('the final absolute deadline closes an active request without a caller abort signal', async t => {
  const { runtime, budget, calls } = await controlledRuntime(t);
  try {
    const result = await runtime.dispatch({ provider: 'baidu', query: 'deadline', deadlineAt: performance.now() + 150 });
    assert.equal(result.attempts[0].status, 'timeout');
    assert.equal(calls.length, 1);
    assert.equal(calls[0].req.destroyed, true);
    assert.equal(budget.snapshot().providers.baidu.dailyCalls, 1);
  } finally { runtime.close(); }
});

async function controlledRuntime(t) {
  const { budget, databasePath } = await ledgerFixture(t);
  const calls = [];
  let sent;
  const runtime = createSearchProviderRuntime({ env: { WAG_SEARCH_BAIDU_ENABLED: '1', APPBUILDER_API_KEY: 'dummy-key', WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED: '1' }, databasePath, now: () => NOW,
    request: (url, options, callback) => {
      const req = new EventEmitter();
      req.destroyed = false;
      req.destroy = () => { req.destroyed = true; };
      req.end = payload => {
        const call = { query: JSON.parse(payload).messages[0].content, req, release() {
          const res = Readable.from(['{"references":[]}']);
          res.statusCode = 200;
          res.headers = {};
          callback(res);
        } };
        calls.push(call);
        sent?.();
      };
      return req;
    } });
  return { runtime, budget, calls, whenSent: () => calls.length ? Promise.resolve() : new Promise(resolve => { sent = resolve; }) };
}

test('one single-flight waiter abort does not cancel another waiter or a late joiner', async t => {
  const { runtime, budget, calls, whenSent } = await controlledRuntime(t);
  try {
    const firstSignal = new AbortController();
    const first = runtime.dispatch({ provider: 'baidu', query: 'same', signal: firstSignal.signal });
    const second = runtime.dispatch({ provider: 'baidu', query: 'same' });
    await whenSent();
    firstSignal.abort();
    assert.equal((await first).attempts[0].status, 'timeout');
    const late = runtime.dispatch({ provider: 'baidu', query: ' same ' });
    assert.equal(calls[0].req.destroyed, false);
    calls[0].release();
    assert.equal((await second).attempts[0].status, 'empty');
    assert.equal((await late).attempts[0].status, 'empty');
    assert.equal(calls.length, 1);
    assert.equal(budget.snapshot().providers.baidu.dailyCalls, 1);
  } finally { runtime.close(); }
});

test('all canceled queued waiters cannot be resurrected into a charged no-send operation', async t => {
  const { runtime, budget, calls, whenSent } = await controlledRuntime(t);
  try {
    const holding = runtime.dispatch({ provider: 'baidu', query: 'holding' });
    await whenSent();
    const cancel = new AbortController();
    const queued = runtime.dispatch({ provider: 'baidu', query: 'queued', signal: cancel.signal });
    cancel.abort();
    assert.equal((await queued).attempts[0].status, 'timeout');
    const late = runtime.dispatch({ provider: 'baidu', query: 'queued' });
    calls[0].release();
    await holding;
    assert.equal((await late).attempts[0].status, 'timeout');
    assert.equal(calls.length, 1);
    assert.equal(budget.snapshot().providers.baidu.dailyCalls, 1, 'cancel before reservation consumes zero allowance');
  } finally { runtime.close(); }
});

test('all single-flight waiters abort after send destroys the request without refund', async t => {
  const { runtime, budget, calls, whenSent } = await controlledRuntime(t);
  try {
    const a = new AbortController();
    const b = new AbortController();
    const first = runtime.dispatch({ provider: 'baidu', query: 'active', signal: a.signal });
    const second = runtime.dispatch({ provider: 'baidu', query: 'active', signal: b.signal });
    await whenSent();
    a.abort();
    assert.equal(calls[0].req.destroyed, false);
    b.abort();
    assert.equal((await first).attempts[0].status, 'timeout');
    assert.equal((await second).attempts[0].status, 'timeout');
    assert.equal(calls[0].req.destroyed, true);
    assert.equal(calls.length, 1);
    assert.equal(budget.snapshot().providers.baidu.dailyCalls, 1, 'sent calls are never refunded');
  } finally { runtime.close(); }
});

test('a cached publisher snapshot cannot verify a release after its capture', async () => {
  for (const [news_window, published, release] of [
    ['rolling_24h', '2026-10-13T12:00:00Z', NOW],
    ['calendar_today', '2026-10-14', Date.parse('2026-10-13T16:00:00Z')],
  ]) {
    let clock = release - 1;
    let reads = 0;
    const router = createProviderRouting({ now: () => clock });
    const search = providerRouting => searchSearxng({
      baseUrl: 'http://searxng.test', input: { query: 'report', time_range: 'day', news_window },
      fetchImpl: fetchRecall, now: () => clock, timeWindowStrict: true, evidencePolicy: 'spec82_page_only',
      providerRouting, verifyPage: candidate => {
        reads++;
        return extractPageEvidence(`<meta property="article:published_time" content="${published}">`,
          candidate.url, {}, new Date(clock).toISOString(), { chinesePublicationDates: true });
      },
    });
    assert.deepEqual((await search(router)).results, []);
    clock = release;
    const replay = await search(router);
    assert.equal(replay.page_verification.read_attempts, 0);
    assert.equal(replay.page_verification.verified_count, 0, news_window);
    assert.equal(reads, 1);
    assert.equal(replay.results.length, 0, news_window);
    const fresh = await search(createProviderRouting({ now: () => clock }));
    assert.equal(fresh.results[0]?.state, 'verified', news_window);
    assert.equal(reads, 2);
  }
});

test('bounded page cache re-evaluates current windows and wider strict week uses seven days', async () => {
  let clock = NOW;
  let reads = 0;
  const router = createProviderRouting({ now: () => clock });
  const read = candidate => {
    reads++;
    return extractPageEvidence('<meta property="article:published_time" content="2026-10-10T10:00:00Z"><article>Report</article>', candidate.url, {}, new Date(clock).toISOString(), { chinesePublicationDates: true });
  };
  const search = time_range => searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'report', time_range },
    fetchImpl: fetchRecall, now: () => clock, timeWindowStrict: true, evidencePolicy: 'spec82_page_only', providerRouting: router, verifyPage: read });
  assert.equal((await search('week')).results.length, 1, 'week is evaluated with a seven-day instant window');
  assert.equal((await search('day')).results.length, 0);
  assert.equal(reads, 1, 'cache holds page evidence, not a window-relative verdict');
  clock = Date.parse('2026-10-17T10:00:00.000Z');
  assert.equal((await search('week')).results.length, 1);
  clock++;
  assert.equal((await search('week')).results.length, 0);
  assert.equal(reads, 1, 'publication ages out while its page is still cached');
  clock = NOW + 7 * 86400000 + 1;
  assert.equal((await search('week')).results.length, 0);
  assert.equal(reads, 2, 'seven-day evidence TTL expires');
});

test('week discovery respects verified news windows and discloses relaxed PAGE retries', async () => {
  const options = { baseUrl: 'http://searxng.test', now: () => NOW, evidencePolicy: 'spec82_page_only',
    verifyPage: candidate => extractPageEvidence('<meta property="article:published_time" content="2026-10-12T14:00:00Z">',
      candidate.url, {}, new Date(NOW).toISOString(), { chinesePublicationDates: true }) };
  const input = { query: 'report', time_range: 'week' };
  for (const news_window of ['rolling_24h', 'calendar_today']) {
    const result = await searchSearxng({ ...options, fetchImpl: fetchRecall,
      input: { ...input, news_mode: 'verified', news_window } });
    assert.equal(result.news_verification.window, news_window);
    assert.equal(result.results.length, news_window === 'rolling_24h' ? 1 : 0);
  }
  let attempts = 0;
  const relaxed = await searchSearxng({ ...options, input,
    fetchImpl: async () => ++attempts === 1 ? { ok: true, json: async () => ({ results: [] }) } : fetchRecall() });
  assert.equal(attempts, 2);
  assert.equal(relaxed.time_range_applied, false);
  assert.equal(relaxed.time_range_enforced, false);
  assert.match(relaxed.time_range_note, /week.*retry dropped/);
});
