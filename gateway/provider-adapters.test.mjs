import assert from 'node:assert/strict';
import test from 'node:test';
import { createProviderAdapter } from './provider-adapters.mjs';
import { createBudgetLedger, runOrderedFallback } from './provider-contract.mjs';

test('legacy string fallback skips disabled adapters without spending and accepts enabled adapters', async () => {
  const budget = createBudgetLedger();
  const result = await runOrderedFallback({ budget, query: '政策', estimateCostCents: name => name === 'baidu' ? 0 : 1,
    providers: [createProviderAdapter({ name: 'aliyun' }), createProviderAdapter({ name: 'baidu', enabled: true, transport: async () => response(fixtures.baidu) })] });
  assert.equal(result.attempts[0].status, 'provider_unconfigured');
  assert.equal(result.results[0].provider, 'baidu');
  assert.equal(budget.snapshot().globalMonthlyCents, 0);
  assert.equal(budget.snapshot().providers.aliyun, undefined);
});

// Synthetic official-shaped responses, not captures or evidence of real provider supply.
const fixtures = {
  baidu: { request_id: 'synthetic', references: [{ title: '合成政策', url: 'https://example.cn/a', content: '合成摘要', website: '合成来源', date: '2026-10-13' }] },
  aliyun: { requestId: 'synthetic', pageItems: [{ title: '合成政策', link: 'https://example.cn/a', snippet: '合成摘要', hostname: '合成来源', publishedTime: '2026-10-13' }] },
  tencent: { Response: { RequestId: 'synthetic', Version: 'lite', Pages: [JSON.stringify({ title: '合成政策', url: 'https://example.cn/a', passage: '合成摘要', site: '合成来源', date: '2026-10-13' })] } },
};
const response = value => ({ status: 200, body: JSON.stringify(value) });
const adapterFor = (name, transport, options = {}) => createProviderAdapter({ name, enabled: true, transport, ...options });

test('Tencent parses the documented SearchPro success envelope and page JSON strings', async () => {
  // Field names and envelope shape follow Tencent's public SearchPro example.
  // Values are synthetic and are not a captured provider response.
  const version = 'flagship';
  const transport = Object.freeze(Object.assign(async () => ({
    ...response({ Response: {
      Pages: [JSON.stringify({
        title: '合成公众号文章',
        url: 'https://mp.weixin.qq.com/s/synthetic-article',
        date: '2026/12/17 09:37:00',
        passage: '合成标准摘要',
        content: '合成动态摘要',
        site: '合成公众号',
        favicon: 'https://example.cn/favicon.ico',
        score: 0.84,
        authority_level: 4,
        pics: [{ caption: '合成图片', origin_url: 'https://example.cn/image.jpg' }],
        deeplinks: [{ title: '合成附件', url: 'https://example.cn/attachment.pdf' }],
      })],
      Query: '合成查询', Version: version, Msg: 'synthetic', RequestId: 'synthetic-request-id',
    } }),
    tencentVersion: version,
  }), { estimatedCostCents: 3 }));
  const tencentCostPolicy = Object.freeze({ transport, version: 'documented-max', costCents: 3 });
  const adapter = adapterFor('tencent', transport, { site: 'mp.weixin.qq.com', tencentCostPolicy });

  assert.deepEqual(await adapter.search({ query: '合成查询' }), [{
    title: '合成公众号文章',
    url: 'https://mp.weixin.qq.com/s/synthetic-article',
    snippet: '合成标准摘要',
    source: '合成公众号',
    claimed_date: '2026/12/17 09:37:00',
    provider: 'tencent',
    date_status: 'claimed',
  }]);
  assert.equal(adapter.posteriorVersion, version);
  assert.deepEqual(adapter.diagnostic, {
    stage: 'complete', auth_success: true, page_count: 1, parsed_page_count: 1, result_count: 1,
  });
});

test('Tencent applies site scope to parsed result hosts before limiting, after validating every page', async () => {
  const page = url => JSON.stringify({ title: '文章', url, site: 'mp.weixin.qq.com' });
  const pages = [
    page('https://mp.weixin.qq.com.example.org/s/out'),
    page('https://news.example.org/?site=mp.weixin.qq.com'),
    page('https://other.mp.weixin.qq.com/s/out'),
  ];
  const transport = async () => response({ Response: { Version: 'lite', Pages: pages } });
  const adapter = adapterFor('tencent', transport, { site: 'mp.weixin.qq.com', maxResults: 1 });
  const input = { query: '公众号' };
  assert.equal((await adapter.search(input)).length, 0);
  pages.push(page('https://MP.WEIXIN.QQ.COM/s/article'), page('https://mp.weixin.qq.com/s/next'));
  assert.deepEqual((await adapter.search(input)).map(row => row.url), ['https://mp.weixin.qq.com/s/article']);
  assert.equal((await adapterFor('tencent', transport).search(input)).length, 5);
  pages.push(JSON.stringify({ title: 'missing URL' }));
  await assert.rejects(adapter.search(input), { kind: 'invalid_response' });
});

test('rejects error/malformed envelopes and classifies failures without leaking upstream text', async () => {
  const cases = [
    ['baidu', response({ code: 216003, message: 'private error', references: [] }), 'upstream_error'],
    ['baidu', response({ ...fixtures.baidu, error_code: 429, error_msg: 'private error' }), 'rate_limited'],
    ['baidu', response({ ...fixtures.baidu, error: { code: 'TooManyRequests', message: 'private' } }), 'rate_limited'],
    ['baidu', response({ references: [], error: { message: 'private' } }), 'invalid_response'],
    ['aliyun', response({ ...fixtures.aliyun, Error: { Code: 'InvalidAccessKeyId', Message: 'private' } }), 'authentication'],
    ['aliyun', response({ pageItems: [], code: 'Failed', errorCode: 'Throttling.User' }), 'rate_limited'],
    ['aliyun', response({ pageItems: [], errorCode: { toString: 'private' } }), 'invalid_response'],
    ['aliyun', response({ code: 'Retrieval.Arrears', message: 'private error', pageItems: [] }), 'upstream_error'],
    ['tencent', response({ Response: { Error: { Code: 'UnauthorizedOperation', Message: 'private error' }, Pages: [] } }), 'authentication'],
    ['tencent', response({ Response: { Version: 'general', Pages: [] } }), 'provider_version_mismatch'],
    ['tencent', response({ Response: { Version: 'flagship', Pages: [] } }), 'provider_version_mismatch'],
    ...[{}, 'bad', { Message: 'failure' }, null].map(Error => ['tencent', response({ Response: { Version: 'lite', Pages: [], Error } }), 'invalid_response']),
    ['baidu', response({}), 'invalid_response'],
    ['aliyun', response({ pageItems: {} }), 'invalid_response'],
    ['tencent', response({ Response: { Version: 'lite', Pages: [{}] } }), 'invalid_response'],
    ['tencent', response({ Response: { Version: 'lite', Pages: ['invalid JSON'] } }), 'invalid_response'],
    ['baidu', { status: 200, body: '{' }, 'invalid_response'],
    ['baidu', { status: 401, body: 'private error' }, 'authentication'],
    ['aliyun', { status: 429, body: 'private error' }, 'rate_limited'],
    ['tencent', { status: 503, body: 'private error' }, 'upstream_error'],
  ];
  for (const [name, reply, kind] of cases) {
    await assert.rejects(adapterFor(name, async () => reply).search({ query: '政策' }), error => error.kind === kind && !error.message.includes('private'));
  }
  await assert.rejects(adapterFor('baidu', async () => { throw new Error('private transport'); }).search({ query: '政策' }), { kind: 'transport_error' });
});

test('bounds response bytes and record count, rejects invalid records, preserves empty/null dates', async () => {
  await assert.rejects(adapterFor('baidu', async () => response(fixtures.baidu), { maxResponseBytes: 32 }).search({ query: '政策' }), { kind: 'response_too_large' });
  const many = { references: [...fixtures.baidu.references, ...fixtures.baidu.references] };
  assert.equal((await adapterFor('baidu', async () => response(many), { maxResults: 1 }).search({ query: '政策' })).length, 1);
  for (const item of [null, [], { title: 'bad', url: 'javascript:bad' }, { title: 'bad', url: 'https://example.cn', date: 123 }, { title: 'bad', url: 'https://example.cn', content: {} }]) {
    await assert.rejects(adapterFor('baidu', async () => response({ references: [item] })).search({ query: '政策' }), { kind: 'invalid_response' });
  }
  const result = await adapterFor('baidu', async () => response({ references: [{ title: '合成', url: 'https://example.cn', date: '   ' }] })).search({ query: '政策' });
  assert.equal(result[0].date_status, 'unknown');
  assert.equal(result[0].claimed_date, null);
  assert.deepEqual(await adapterFor('aliyun', async () => response({ pageItems: [] })).search({ query: '政策' }), []);
});

test('builds documented requests and stable provider-separated cache identities', async () => {
  const bodies = {
    baidu: { messages: [{ role: 'user', content: '政策' }], search_source: 'baidu_search_v2', resource_type_filter: [{ type: 'web', top_k: 10 }] },
    aliyun: { query: '政策', engineType: 'CNLiteBasic', timeRange: 'OneDay', advancedParams: { numResults: '10' }, contents: { mainText: false, markdownText: false, summary: false } },
    tencent: { Query: '政策', Site: 'mp.weixin.qq.com', Freshness: 'd1' },
  };
  const keys = new Set();
  for (const name of Object.keys(fixtures)) {
    const adapter = adapterFor(name, async request => {
      assert.deepEqual(request.body, bodies[name]);
      assert.equal(request.headers, undefined); // No auth guesses or secrets.
      assert.equal(request.maxResponseBytes, 262144);
      assert.equal(request.signal instanceof AbortSignal, true);
      if (name === 'tencent') assert.deepEqual(request.api, { action: 'SearchPro', version: '2025-05-08' });
      return response(fixtures[name]);
    }, name === 'tencent' ? { site: 'mp.weixin.qq.com' } : {});
    const input = { query: '  政策  ', mode: 'strict', timeWindow: 'day' };
    await adapter.search(input);
    assert.deepEqual(adapter.cacheIdentity(input), adapter.cacheIdentity({ ...input, query: '政策' }));
    assert.equal(adapter.cacheIdentity(input).ttlMs, 3600000);
    assert.equal(adapter.cacheIdentity({ query: '政策', mode: 'news' }).ttlMs, 7200000);
    assert.equal(adapter.cacheIdentity({ query: '政策' }).ttlMs, 86400000);
    keys.add(adapter.cacheIdentity(input).key);
    for (const invalid of [{ query: '' }, { query: 'x'.repeat(501) }, { query: 'x', mode: 'invalid' }, { query: 'x', timeWindow: {} }]) {
      await assert.rejects(adapter.search(invalid), TypeError);
    }
  }
  assert.equal(keys.size, 3);
  assert.notEqual(adapterFor('tencent', async () => {}, { site: 'mp.weixin.qq.com' }).cacheIdentity({ query: 'x' }).key,
    adapterFor('tencent', async () => {}).cacheIdentity({ query: 'x' }).key);
});

test('maps the public rolling week window to each existing provider hint', async () => {
  const expected = {
    baidu: { messages: [{ role: 'user', content: '政策' }], search_source: 'baidu_search_v2',
      resource_type_filter: [{ type: 'web', top_k: 10 }], search_recency_filter: 'week' },
    aliyun: { query: '政策', engineType: 'CNLiteBasic', timeRange: 'OneWeek',
      advancedParams: { numResults: '10' }, contents: { mainText: false, markdownText: false, summary: false } },
    tencent: { Query: '政策', Freshness: 'd7' },
  };
  for (const name of Object.keys(fixtures)) {
    let request;
    const adapter = adapterFor(name, async value => {
      request = value;
      return response(fixtures[name]);
    });
    await adapter.search({ query: '政策', mode: 'general', timeWindow: 'week' });
    assert.equal(request.endpoint, {
      baidu: 'https://qianfan.baidubce.com/v2/ai_search/web_search',
      aliyun: 'https://cloud-iqs.aliyuncs.com/search/unified',
      tencent: 'https://wsa.tencentcloudapi.com/',
    }[name]);
    assert.deepEqual(request.body, expected[name]);
  }
});

test('deadline aborts even an uncooperative transport and observes late rejection', async () => {
  let signal;
  const adapter = adapterFor('baidu', request => {
    signal = request.signal;
    return new Promise((resolve, reject) => setTimeout(() => reject(new Error('late private error')), 80));
  }, { timeoutMs: 10 });
  await assert.rejects(adapter.search({ query: '政策' }), { kind: 'timeout' });
  assert.equal(signal.aborted, true);
});

test('explicit frozen documented-max binding accepts only matching known Tencent posterior versions', async () => {
  for (const version of ['general', 'flagship', 'lite', 'standard']) {
    const transport = Object.freeze(Object.assign(async () => ({ ...response({ Response: { Version: version, Pages: fixtures.tencent.Response.Pages } }), tencentVersion: version }), { estimatedCostCents: 3 }));
    const tencentCostPolicy = Object.freeze({ transport, version: 'documented-max', costCents: 3 });
    const adapter = adapterFor('tencent', transport, { tencentCostPolicy });
    assert.equal((await adapter.search({ query: '公众号' })).length, 1);
    assert.equal(adapter.posteriorVersion, version);
  }
  const mismatched = Object.freeze(Object.assign(async () => ({ ...response({ Response: { Version: 'standard', Pages: [] } }), tencentVersion: 'lite' }), { estimatedCostCents: 3 }));
  await assert.rejects(adapterFor('tencent', mismatched, { tencentCostPolicy: Object.freeze({ transport: mismatched, version: 'documented-max', costCents: 3 }) }).search({ query: '政策' }), { kind: 'provider_version_mismatch' });
  assert.throws(() => adapterFor('tencent', mismatched, { tencentCostPolicy: { transport: mismatched, version: 'documented-max', costCents: 3 } }), TypeError);
  const cheap = Object.freeze(Object.assign(async () => {}, { estimatedCostCents: 2 }));
  assert.throws(() => adapterFor('tencent', cheap, { tencentCostPolicy: Object.freeze({ transport: cheap, version: 'documented-max', costCents: 2 }) }), TypeError);
});

test('Tencent version and authentication success commit only after every record validates', async () => {
  const adapter = adapterFor('tencent', async () => response({ Response: {
    Version: 'lite', Pages: [fixtures.tencent.Response.Pages[0], JSON.stringify({ title: 'malformed record' })],
  } }));
  await assert.rejects(adapter.search({ query: '政策' }), error => {
    assert.equal(error.kind, 'invalid_response');
    assert.equal(error.diagnostic?.stage, 'record_validation');
    assert.notEqual(error.diagnostic?.auth_success, true);
    return true;
  });
  assert.equal(adapter.posteriorVersion, null);
});

for (const name of Object.keys(fixtures)) {
  test(`${name} maps official fields to claimed-only results and remains disabled by default`, async () => {
    let called = false;
    const transport = async () => { called = true; return response(fixtures[name]); };
    await assert.rejects(createProviderAdapter({ name, transport }).search({ query: '政策' }), { kind: 'provider_unconfigured' });
    assert.equal(called, false);
    const adapter = createProviderAdapter({ name, transport, enabled: true });
    assert.deepEqual(await adapter.search({ query: '政策' }), [{
      title: '合成政策', url: 'https://example.cn/a', snippet: '合成摘要', source: '合成来源',
      claimed_date: '2026-10-13', provider: name, date_status: 'claimed',
    }]);
  });
}
