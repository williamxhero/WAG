import assert from 'node:assert/strict';
import test from 'node:test';
import { createServer } from 'node:http';
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { listenHttp } from './fixtures/safe-listen.mjs';
import { buildSearchParams, publicationDateCoverage, searchSearxng, selectEngineLayer } from './search.mjs';
import { extractPageEvidence } from './evidence-metadata.mjs';
import { createEngineHealth, enginePoolConfig } from './engine-health.mjs';

const nativeDescriptor = { version: 2, contract: 'wag.outbound.v2', artifact_digest: 'a'.repeat(64),
  registry_digest: 'b'.repeat(64), config_digest: 'c'.repeat(64) };

function nativeStatus(status, entries) {
  return { ...nativeDescriptor, status, enabled: true, retryable: status === 'complete',
    engines: entries.map(entry => ({ engine: 'bing', category: 'news', reason: null, outcome: null,
      reservations: 0, connection_attempts: null, http_attempts: null, result_count: null, elapsed_s: null,
      deadline_exceeded: false, ...entry })) };
}

test('protected free recall reports provenance without publisher reads or date promotion', async () => {
  for (const category of ['general', 'news']) {
    const engine = category === 'general' ? 's1search' : 'chinaso news';
    const summary = nativeStatus('complete', [{ engine, category, status: 'admitted', outcome: 'ok',
      reservations: 1, connection_attempts: 1, http_attempts: 1, result_count: 3, elapsed_s: 0.1 }]);
    const results = ['article', '2025/01/15/story', 'report'].map((path, index) => ({
      url: 'https://example.org/' + path, engine, category, title: 'Story ' + index, content: 'Story details',
      ...(index === 2 ? { publishedDate: '2025-01-16T09:00:00Z' } : {}),
    }));
    let sends = 0;
    const result = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'Story', categories: category },
      enginePools: { [category]: [engine] },
      protectionState: { snapshot: async () => ({ enabled: true, descriptor: nativeDescriptor }) },
      verifyPage: () => assert.fail('unexpected page read'),
      fetchImpl: async () => { sends++; return Response.json({ results, outbound_protection: summary }); } });
    assert.equal(sends, 1);
    assert.equal(result.results.length, 3);
    for (const item of result.results) {
      assert.equal(item.provider, 'searxng');
      assert.deepEqual(item.providers, ['searxng']);
      assert.equal(item.engine, engine);
      assert.equal(item.cluster_representative, false);
      assert.equal(item.policy, 'spec78_legacy');
      assert.equal(item.spec82_evidence.published_at, null);
      assert.deepEqual([item.date_level, item.state], item.url.endsWith('report') ? ['E4', 'claimed']
        : item.url.endsWith('story') ? ['E3', 'unknown'] : ['E5', 'unknown']);
      if (item.state === 'claimed') assert.equal(item.published_at, '2025-01-16T09:00:00.000Z');
    }
  }
});

test('ChinaSo long-question guidance preserves the request and requires confirmed empty news', async () => {
  const question = '今年的世界人工智能大会有哪些新成果';
  for (const [query, engine, count, hint] of [
    [question, 'chinaso news', 0, true], ['人工智能大会', 'chinaso news', 0, false],
    [question, 'bing', 0, false], [question, 'chinaso news', null, false],
    ['World conference on AI', 'chinaso news', 0, false],
  ]) {
    let sends = 0;
    const result = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query, categories: 'news' },
      enginePools: { news: [engine] }, fetchImpl: async url => {
        sends++;
        assert.equal(new URL(url).searchParams.get('q'), query);
        return Response.json({ results: [], outbound_protection: nativeStatus('complete', [
          { engine, status: 'admitted', outcome: 'empty', result_count: count, reservations: 1, connection_attempts: 1, http_attempts: 1 },
        ]) });
      } });
    assert.equal(sends, 1);
    assert.equal(result.zero_result_reason, count === null ? 'unknown' : 'confirmed_empty');
    assert.equal(Object.hasOwn(result, 'query_hint'), hint);
  }
});

test('off-pool admissions cannot supply results, cause retries or exclude a different engine', async () => {
  const config = enginePoolConfig({ WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_GENERAL: 's1search',
    WAG_SEARCH_EXPLICIT_GENERAL: 'kozmonavt' });
  const engineHealth = createEngineHealth(config);
  let sends = 0;
  for (const outcome of ['ok', 'timeout']) {
    const ok = outcome === 'ok';
    const summary = nativeStatus(ok ? 'complete' : 'partial', [{ engine: 'kozmonavt', category: 'general',
      status: 'admitted', outcome, reservations: 1, connection_attempts: 1, http_attempts: 1,
      result_count: ok ? 1 : 0, elapsed_s: 0.1 }]);
    await assert.rejects(searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'museum' },
      enginePools: { general: config.defaultGeneral }, engineHealth,
      protectionState: { snapshot: async () => ({ enabled: true, descriptor: nativeDescriptor }) },
      fetchImpl: async url => {
        sends++;
        assert.equal(new URL(url).searchParams.get('engines'), 's1search');
        return Response.json({ outbound_protection: summary, results: ok
          ? [{ engine: 'kozmonavt', url: 'https://example.org/', title: 'Museum' }] : [] });
      },
    }), { kind: 'outbound_protection_refused', blockedReason: 'provenance_error', retryable: false, protection: summary });
    assert.equal(engineHealth.shouldSkip('kozmonavt'), false);
  }
  assert.equal(sends, 2);
});

test('empty image recall distinguishes admission, evidence and discarded candidates', async () => {
  const search = (entries, results = []) => searchSearxng({
    baseUrl: 'http://searxng.test', input: { query: 'museum', categories: 'images' },
    enginePools: { images: ['bing'] },
    fetchImpl: async () => Response.json({ results, outbound_protection: nativeStatus('complete',
      entries.map(entry => ({ category: 'images', ...entry }))) }),
  });
  const empty = { status: 'admitted', outcome: 'empty', result_count: 0 };
  assert.equal((await search([empty])).zero_result_reason, 'confirmed_empty');
  assert.equal((await search([{ status: 'skipped' }])).zero_result_reason, 'no_engine_admitted');
  assert.equal((await search([{ ...empty, result_count: null }])).zero_result_reason, 'unknown');
  const ok = { status: 'admitted', outcome: 'ok', result_count: 1 };
  const row = { engine: 'bing', title: 'museum', url: 'https://example.org/museum' };
  assert.equal((await search([ok], [row])).zero_result_reason, 'no_eligible_results');
  const hit = await search([ok], [{ ...row, img_src: 'https://example.org/image.png' }]);
  assert.equal(hit.results.length, 1);
  assert.equal(Object.hasOwn(hit, 'zero_result_reason'), false);
  const image = { ...row, img_src: 'https://example.org/image.png' };
  const deduped = await search([{ ...ok, result_count: 3 }], [image, image]);
  assert.equal(deduped.image_counts.duplicates, 1);
  assert.equal(deduped.results.length, 1);
  const timeout = { category: 'images', status: 'admitted', outcome: 'timeout' };
  await assert.rejects(searchSearxng({
    baseUrl: 'http://searxng.test', input: { query: 'museum', categories: 'images' },
    enginePools: { images: ['bing', 'iconify'] }, engineHealth: createEngineHealth(),
    fetchImpl: async () => Response.json({ results: [image], outbound_protection: nativeStatus('partial',
      [timeout, { ...ok, category: 'images', engine: 'iconify' }]) }),
  }), { kind: 'outbound_protection_refused', blockedReason: 'provenance_error', retryable: false });
});

test('empty relaxed recall preserves evidence of first-attempt failures', async () => {
  let calls = 0;
  const result = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'museum' },
    engineHealth: createEngineHealth(), enginePools: { general: ['bing', 'other'] },
    fetchImpl: async () => Response.json({ results: [], unresponsive_engines: ++calls === 1 ? [['bing', 'timeout']] : [] }) });
  assert.equal(calls, 2);
  assert.equal(result.zero_result_reason, 'engine_failure_reported');
});

test('a dollar-marked Fynd query suffix cannot establish title relevance by itself', async () => {
  const query = '中国科学院';
  const titles = ['体育直播_比分直播 中国科学院$', '比赛直播 中国科学院＄', '中国科学院大学 中国科学院$',
    '研究进展 - 中国科学院', '中国科学院项目经费 $50', '国际论坛 中国科学院$'];
  const results = titles.map((title, i) => ({ title, content: query, url: 'https://example.org/' + i,
    engine: i === 5 ? 's1search' : 'fynd' }));
  const reply = await searchSearxng({ baseUrl: 'http://searxng.test', input: { query },
    enginePools: { general: ['fynd', 's1search'] }, engineHealth: createEngineHealth(),
    fetchImpl: async () => Response.json({ results, number_of_results: titles.length }) });
  assert.deepEqual(reply.results.map(row => row.title), titles.slice(2));
  assert.deepEqual(reply.filtered_reasons, { insufficient_title_overlap: 2 });
  assert.equal(reply.number_of_results, 4);
});

test('Fynd compact Han queries require title evidence before routing or counting results', async () => {
  const rows = [
    ['fynd', '钱包下载'], ['fynd', '故宫博物院院刊'], ['s1search', 'Museum'],
    ['fynd', '故宫电视剧'], ['fynd', '地方博物馆与博物院'], ['fynd', '影视在线播放'],
  ].map(([engine, title], i) => ({ engine, title, url: 'https://example.org/' + i, content: '故宫博物院' }));
  const search = (query, options = {}, results = rows) => searchSearxng({
    baseUrl: 'http://searxng.test', input: { query },
    enginePools: { general: ['s1search', 'fynd'] }, engineHealth: createEngineHealth(),
    fetchImpl: async () => Response.json({ results, number_of_results: 99 }), ...options,
  });
  const expected = [rows[1], rows[2], rows[4]].map(row => row.title);
  for (const options of [{}, { evidencePolicy: 'spec82_page_only' }]) {
    const response = await search('故宫博物院', options);
    assert.deepEqual(response.results.map(row => row.title), expected);
    assert.equal(response.number_of_results, 3);
    assert.deepEqual(response.filtered_reasons, { insufficient_title_overlap: 3 });
  }
  const empty = await search('故宫博物院', {}, [rows[0]]);
  assert.equal(empty.number_of_results, 0);
  assert.equal(empty.attempts, 1);
  const explicit = await search('故宫博物院', { input: { query: '故宫博物院', engines: 'fynd' } },
    rows.filter(row => row.engine === 'fynd'));
  assert.deepEqual(explicit.results.map(row => row.title), [rows[1].title, rows[4].title]);
  const repeated = await search('人人人人', {}, [{ ...rows[0], title: '人人参与' }]);
  assert.equal(repeated.results.length, 1);
  for (const [query, options] of [['Palace Museum'], ['故宫 museum'], ['故宫博物院', { qualityFilter: false }],
    ['故宫博物院', { newsMode: 'ranked' }], ['故宫博物院的开放时间'], ['宫']]) {
    assert.equal((await search(query, options)).results.length, rows.length);
  }
});

test('native timeout cools only the failed engine and an admitted empty probe clears its backoff', async () => {
  let t = 0;
  const engineHealth = createEngineHealth({ cooldownMs: 10, stateTtlMs: 100 });
  const selected = [];
  const responses = [];
  const search = () => searchSearxng({
    baseUrl: 'http://searxng.test', input: { query: 'report' }, now: () => t,
    enginePools: { general: ['bing', 'yandex'] }, engineHealth,
    protectionState: { snapshot: async () => ({ enabled: true, descriptor: nativeDescriptor }) },
    fetchImpl: async url => {
      selected.push(new URL(url).searchParams.get('engines'));
      assert.ok(responses.length, 'unexpected retry');
      return Response.json(responses.shift());
    },
  });
  const ok = { engine: 'yandex', status: 'admitted', outcome: 'ok', result_count: 1 };
  const hit = { title: 'report', url: 'https://example.org/report', engine: 'yandex' };
  const timeout = { status: 'admitted', outcome: 'timeout', deadline_exceeded: true };
  const partial = nativeStatus('partial', [ok, timeout, { ...timeout, category: 'general' }]);
  responses.push({ results: [hit], outbound_protection: partial,
    unresponsive_engines: [['yandex', 'timeout'], ['bing', 'sensitive detail timeout']] });
  const first = await search();
  assert.deepEqual(first.cooldown_engines, [{ engine: 'bing', reason: 'timeout', failure_class: 'timeout', until_ms: 10 }]);
  assert.equal(first.retryable, false);
  assert.equal(first.unresponsive_engines, undefined);
  t = 9;
  responses.push({ results: [hit], outbound_protection: nativeStatus('complete', [ok]) });
  await search();
  t = 10;
  responses.push({ results: [hit], outbound_protection: nativeStatus('complete',
    [ok, { status: 'admitted', outcome: 'empty', result_count: 0 }]) });
  await search();
  t = 11;
  responses.push({ results: [], outbound_protection: nativeStatus('partial', [timeout]) });
  await assert.rejects(search(), { kind: 'outbound_protection_refused', retryable: false });
  assert.equal(engineHealth.snapshot(t).cooldown_engines[0].until_ms, 21);
  assert.deepEqual(selected, ['bing,yandex', 'yandex', 'bing,yandex', 'bing,yandex']);
});

test('a validated upstream HTTP failure cools the timed-out image engine before another explicit call', async () => {
  const engineHealth = createEngineHealth();
  let sends = 0;
  const search = () => searchSearxng({
    baseUrl: 'http://searxng.test', input: { query: 'cat', categories: 'images', engines: 'wikicommons.images' },
    enginePools: { images: ['wikicommons.images', 'artic'] }, engineHealth,
    protectionState: { snapshot: async () => ({ enabled: true, descriptor: nativeDescriptor }) },
    fetchImpl: async () => {
      sends++;
      return Response.json({ results: [], outbound_protection: nativeStatus('partial', [
        { engine: 'wikicommons.images', category: 'images', status: 'admitted', outcome: 'timeout' },
      ]) }, { status: 503 });
    },
  });
  await assert.rejects(search(), { kind: 'outbound_protection_refused', blockedReason: 'timeout' });
  await assert.rejects(search(), { kind: 'search_engine_pool_empty' });
  assert.equal(sends, 1);
  assert.equal(engineHealth.shouldSkip('artic'), false);
});

test('a partial result retains the healthy engine and excludes a refused redirect across restarts', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'wag-redirect-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const config = enginePoolConfig({ WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_EXCLUSION_DIR: dir,
    WAG_SEARCH_ENGINE_POOL_GENERAL: '360search,s1search' });
  const selected = [];
  const hit = { url: 'https://example.org/museum', title: 'Museum', engine: 's1search' };
  const ok = { category: 'general', engine: 's1search', status: 'admitted', outcome: 'ok', result_count: 1 };
  const refused = { category: 'general', engine: '360search', status: 'admitted', outcome: 'redirect_refused' };
  const search = () => searchSearxng({
    baseUrl: 'http://searxng.test', input: { query: 'museum' },
    enginePools: config.pools, engineHealth: createEngineHealth(config),
    protectionState: { snapshot: async () => ({ enabled: true, descriptor: nativeDescriptor }) },
    fetchImpl: async url => {
      selected.push(new URL(url).searchParams.get('engines'));
      return Response.json({ results: [hit], outbound_protection: selected.length === 1
        ? nativeStatus('partial', [refused, ok]) : nativeStatus('complete', [ok]) });
    },
  });
  assert.equal((await search()).results[0].url, hit.url);
  assert.equal((await search()).results[0].url, hit.url);
  assert.deepEqual(selected, ['360search,s1search', 's1search']);
});

test('reviewed image timeouts survive TTL, late success and a gateway restart for explicit and default calls', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'wag-exclusion-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const config = enginePoolConfig({ WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_IMAGES: 'artic',
    WAG_SEARCH_EXCLUSION_DIR: dir, WAG_SEARCH_ENGINE_COOLDOWN_MS: '10', WAG_SEARCH_ENGINE_STATE_TTL_MS: '20' });
  const health = createEngineHealth(config);
  let sends = 0;
  const options = { baseUrl: 'http://searxng.test', enginePools: config.pools, engineHealth: health,
    input: { query: 'private query', categories: 'images' }, now: () => 1,
    protectionState: { snapshot: async () => ({ enabled: true, descriptor: nativeDescriptor }) },
    fetchImpl: async () => {
      sends++;
      return Response.json({ results: [], outbound_protection: nativeStatus('partial', [
        { engine: 'artic', category: 'images', status: 'admitted', outcome: 'timeout' },
      ]) }, { status: 503 });
    } };
  await assert.rejects(searchSearxng(options), { blockedReason: 'timeout' });
  health.recordSuccess('artic');
  assert.deepEqual(readdirSync(dir), ['artic.disabled']);
  assert.equal(readFileSync(join(dir, 'artic.disabled'), 'utf8'), 'timeout\n');
  for (const engineHealth of [health, createEngineHealth(config)]) {
    for (const engines of [undefined, 'ARTIC']) {
      await assert.rejects(searchSearxng({ ...options, engineHealth, now: () => 10000,
        input: { ...options.input, engines } }), { kind: 'search_engine_pool_empty' });
    }
  }
  assert.equal(sends, 1);
});

test('protected partial results never trigger empty retry, provider completion or GDELT', async () => {
  let searches = 0;
  let providers = 0;
  let gdelt = 0;
  const reads = [];
  const now = Date.parse('2026-12-05T12:00:00Z');
  const partial = nativeStatus('partial', [{ status: 'admitted', outcome: 'ok', result_count: 1 },
    { status: 'refused', reason: 'storage_error', engine: 'yandex' }]);
  const strictNews = { time_window_strict: true, news_mode: 'verified', news_source: 'hybrid' };
  const search = (results, extra = {}) => searchSearxng({ baseUrl: 'http://searxng.test', evidencePolicy: 'spec82_page_only',
    timeWindowStrict: extra.time_window_strict, now: () => now,
    input: { query: 'report', time_range: 'day', ...extra },
    fetchImpl: async () => {
      searches++;
      return Response.json({ results, outbound_protection: partial });
    },
    providerRouting: { active: true, search: async () => { providers++; } },
    discoverGdelt: async () => { gdelt++; },
    verifyPage: async candidate => {
      reads.push(candidate.url);
      const html = candidate.url.endsWith('/dated')
        ? '<meta property="article:published_time" content="2026-12-05T10:00:00Z">'
        : '<article>Undated report</article>';
      return extractPageEvidence(html, candidate.url, {}, new Date(now).toISOString());
    },
  });
  const undated = { title: 'Report', url: 'https://example.com/article', content: 'Text' };
  const dated = { ...undated, url: 'https://example.org/dated' };
  const data = await search([undated]);
  assert.equal(data.degraded, true);
  assert.equal(data.evidence_policy, 'spec82_page_only');
  assert.equal(data.results[0].policy, 'spec82_page_only');
  assert.equal(data.results[0].provider, 'searxng');
  assert.equal(data.results[0].cluster_representative, false);
  assert.equal(data.time_range_enforced, false);
  assert.equal(data.results[0].time_range_status, 'unverified');
  assert.deepEqual(reads, []);
  const singleRead = await search([dated], { ...strictNews, news_max_reads: 1 });
  assert.equal(singleRead.results[0].url, dated.url);
  assert.equal(singleRead.results[0].cluster_representative, false);
  assert.equal(singleRead.page_verification.read_attempts, 1);
  const verified = await search([dated, undated], { ...strictNews, news_max_reads: 2 });
  assert.deepEqual(verified.results.map(item => [item.url, item.state]), [[dated.url, 'verified']]);
  assert.deepEqual(verified.outbound_protection, partial);
  assert.equal(verified.degraded, true);
  assert.equal(verified.retryable, false);
  assert.equal(verified.time_range_enforced, true);
  assert.equal(verified.page_verification.read_attempts, 2);
  assert.deepEqual(verified.provider_attempts, []);
  const refusal = { kind: 'outbound_protection_refused', blockedReason: 'storage_error', retryable: false };
  await assert.rejects(search([undated], strictNews), refusal);
  await assert.rejects(search([]), refusal);
  assert.deepEqual(reads.toSorted(), [dated.url, dated.url, undated.url, undated.url].toSorted());
  assert.deepEqual({ searches, providers, gdelt }, { searches: 5, providers: 0, gdelt: 0 });
});

test('native challenge and rate refusals keep usable hits but stop strict page reads', async () => {
  for (const entry of [{ status: 'admitted', outcome: 'captcha' }, { status: 'admitted', outcome: 'rate_limited' },
    { status: 'admitted', outcome: 'challenge_unknown' }, { status: 'refused', reason: 'engine_rate' },
    { status: 'admitted', outcome: 'access_denied' },
    { status: 'refused', reason: 'lock_busy' }]) {
    const partial = nativeStatus('partial', [{ status: 'admitted', outcome: 'ok', result_count: 1 },
      { ...entry, engine: 'yandex' }]);
    let reads = 0;
    const options = { baseUrl: 'http://searxng.test', evidencePolicy: 'spec82_page_only',
      input: { query: 'report', time_range: 'day' },
      fetchImpl: async () => Response.json({ results: [{ title: 'report', url: 'https://example.org/report',
        content: 'report', engine: 'bing' }], outbound_protection: partial }),
      verifyPage: async () => { reads++; },
    };

    const hit = await searchSearxng(options);
    assert.equal(hit.results.length, 1);
    assert.equal(hit.retryable, false);
    assert.equal(reads, 0);
  }
});

test('publicationDateCoverage separates date precision, search claims and page-verified dates', () => {
  assert.deepEqual(publicationDateCoverage([
    { published_at: '2026-12-27T10:00:00Z', published_on: '2026-12-27',
      temporal_evidence: [{ kind: 'published_at', value: '2026-12-27T10:00:00Z', source: 'searxng.result.publishedDate' }] },
    { published_at: null, published_on: '2026-12-26',
      spec82_evidence: { status: 'verified', evidence_level: 'E2' } },
    { published_at: null, published_on: null },
  ]), { total: 3, published_at: 1, published_on: 2, any_date: 2, search_engine_claims: 1, page_verified: 0 });
  assert.deepEqual(publicationDateCoverage(undefined), { total: 0, published_at: 0, published_on: 0, any_date: 0,
    search_engine_claims: 0, page_verified: 0 });
});

test('ambiguous native status cannot turn refusal into an empty retry', async () => {
  const body = JSON.stringify({ results: [], outbound_protection: nativeStatus('complete', []) })
    .replace('"status"', '"status":"refused","st\\u0061tus"');
  let sends = 0;
  await assert.rejects(searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'q' },
    protectionState: { snapshot: async () => ({ enabled: true, descriptor: nativeDescriptor }) },
    fetchImpl: async () => { sends++; return new Response(body); },
  }), { kind: 'outbound_protection_refused', blockedReason: 'provenance_error', retryable: false });
  assert.equal(sends, 1);
});

test('required native identity rejects missing, malformed or drifted replies before fallback', async () => {
  for (const outbound_protection of [undefined, { ...nativeStatus('complete', []), version: 1 },
    { ...nativeStatus('complete', []), artifact_digest: 'e'.repeat(64) }]) {
    let sends = 0;
    await assert.rejects(searchSearxng({ baseUrl: 'http://searxng.test', input: { query: 'q' },
      protectionState: { snapshot: async () => ({ enabled: true, descriptor: nativeDescriptor }) },
      fetchImpl: async () => { sends++; return Response.json({ results: [], outbound_protection }); },
    }), { kind: 'outbound_protection_refused', blockedReason: 'provenance_error', retryable: false });
    assert.equal(sends, 1);
  }
});

test('protected news without a time filter reports a confirmed empty response once', async () => {
  const summary = nativeStatus('complete', [{ engine: 'chinaso news', status: 'admitted',
    outcome: 'empty', result_count: 0, reservations: 1, connection_attempts: 1, http_attempts: 1 }]);
  let sends = 0;
  const result = await searchSearxng({
    baseUrl: 'http://searxng.test', input: { query: 'report', categories: 'news', news_mode: 'ranked' },
    enginePools: { news: ['chinaso news'] },
    protectionState: { snapshot: async () => ({ enabled: true, descriptor: nativeDescriptor }) },
    fetchImpl: async () => {
      sends++;
      return Response.json({ results: [], outbound_protection: summary });
    },
  });
  assert.equal(sends, 1);
  assert.equal(result.attempts, 1);
  assert.equal(result.zero_result_reason, 'confirmed_empty');
  assert.equal(result.stages_ms.search_retry_ms, undefined);
});

test('ordinary empty retry does not hide a subsequent native refusal', async () => {
  const refusal = nativeStatus('unfinished', [{ status: 'unfinished', reason: 'unfinished_attempt', deadline_exceeded: true }]);
  const responses = [{ results: [], outbound_protection: nativeStatus('complete', [{ status: 'admitted', outcome: 'empty' }]) },
    { results: [], outbound_protection: refusal }];
  await assert.rejects(searchFixture(responses, { query: 'report', time_range: 'day' }),
    { kind: 'outbound_protection_refused', blockedReason: 'unfinished_attempt', retryable: false });
  assert.equal(responses.length, 0);
});

async function searchFixture(bodies, input = { query: 'example' }) {
  const requests = [];
  const result = await searchSearxng({
    baseUrl: 'http://searxng.test/',
    input,
    fetchImpl: async url => {
      requests.push(new URL(url));
      assert.notEqual(bodies.length, 0, 'search must not make an extra attempt');
      return { ok: true, json: async () => bodies.shift() };
    },
  });
  assert.equal(bodies.length, 0);
  return { result, requests };
}

test('search parameters preserve filters and map page to SearXNG pageno', () => {
  const params = buildSearchParams({
    query: 'gold price',
    categories: 'news',
    engines: 'google,bing',
    language: 'en',
    time_range: 'day',
    page: 2,
  });
  assert.equal(params.get('q'), 'gold price');
  assert.equal(params.get('categories'), 'news');
  assert.equal(params.get('engines'), 'google,bing');
  assert.equal(params.get('language'), 'en');
  assert.equal(params.get('time_range'), 'day');
  assert.equal(params.get('pageno'), '2');

  const relaxed = buildSearchParams({ query: 'gold price', time_range: 'day' }, { relaxed: true });
  assert.equal(relaxed.has('time_range'), false);
});

test('configured pools fail closed when every engine is cooling instead of falling back to the default pool', async () => {
  let sends = 0;
  await assert.rejects(searchSearxng({
    baseUrl: 'http://searxng.test',
    input: { query: 'cooldown' },
    enginePools: { general: ['quark'] },
    engineHealth: { shouldSkip: () => true },
    fetchImpl: async () => { sends++; return Response.json({ results: [] }); },
  }), error => error.kind === 'search_engine_pool_empty'
    && error.retryable === false
    && error.engine_pool.layer === 'general'
    && error.engine_pool.cooling.join(',') === 'quark');
  assert.equal(sends, 0);
});

test('strict pools fail closed when all configured engines reject the requested time range', async () => {
  let sends = 0;
  await assert.rejects(searchSearxng({
    baseUrl: 'http://searxng.test',
    input: { query: 'strict', time_range: 'day' },
    enginePools: { strict: ['yandex'] },
    fetchImpl: async () => { sends++; return Response.json({ results: [] }); },
  }), error => error.kind === 'search_engine_pool_empty'
    && error.retryable === false
    && error.engine_pool.layer === 'strict'
    && error.engine_pool.rejected.join(',') === 'yandex');
  assert.equal(sends, 0);
});

test('release probes refuse provider intent before consuming ingress or sending recall', async () => {
  const releaseId = 'e'.repeat(32);
  for (const wechat_intent of [true, false]) {
    await assert.rejects(searchSearxng({ baseUrl: 'http://searxng.test', releaseId,
      input: { query: 'report', wechat_intent },
      protectionState: { snapshot: () => assert.fail('unexpected snapshot'), consumeReleaseIngress: () => assert.fail('unexpected ingress') },
      fetchImpl: () => assert.fail('unexpected recall'),
    }), error => error.blockedReason === 'provenance_error' && error.unsentReleaseId === releaseId);
  }
});

test('an empty strict pool refuses before release ingress and reports the unsent release ID', async () => {
  const releaseId = 'd'.repeat(32);
  let consumes = 0;
  let sends = 0;
  await assert.rejects(searchSearxng({
    baseUrl: 'http://searxng.test',
    input: { query: 'strict release', time_range: 'day' },
    releaseId,
    protectionState: {
      snapshot: async () => ({ enabled: true, descriptor: { status: 'complete' } }),
      consumeReleaseIngress: async () => { consumes++; return { success: true }; },
    },
    enginePools: { strict: ['bing'] },
    fetchImpl: async () => { sends++; return Response.json({ results: [] }); },
  }), error => error.kind === 'search_engine_pool_empty'
    && error.retryable === false
    && error.unsentReleaseId === releaseId);
  assert.equal(consumes, 0, 'empty pool must not consume a one-time release receipt');
  assert.equal(sends, 0, 'empty pool must not start a backend transaction');
});
test('empty search retries once without time range and exposes unresponsive engines', async () => {
  const requests = [];
  const bodies = [
    { results: [], number_of_results: 0, unresponsive_engines: [['google', 'timeout']] },
    { results: [{ title: 'Gold', url: 'https://example.com/2026/10/02/gold', content: 'Summary', engine: 'bing' }], number_of_results: 1, unresponsive_engines: [['brave', 'blocked']] },
  ];
  const result = await searchSearxng({
    baseUrl: 'http://searxng.test/',
    input: { query: 'gold price', time_range: 'day' },
    fetchImpl: async (url, options) => {
      requests.push({ url, options });
      return { ok: true, json: async () => bodies.shift() };
    },
  });

  assert.equal(requests.length, 2);
  assert.match(requests[0].url, /time_range=day/);
  assert.doesNotMatch(requests[1].url, /time_range=/);
  assert.equal(result.attempts, 2);
  assert.equal(result.number_of_results, 1);
  assert.deepEqual(result.unresponsive_engines, [['brave', 'blocked']]);
  assert.equal(result.results[0].published_on, '2026-10-02');
  assert.equal(result.results[0].precision, 'day');
  assert.equal(typeof result.stages_ms.search_retry_ms, 'number');
});

test('legacy access-denied diagnostics stop empty retries and mark the response degraded', async () => {
  for (const reason of ['拒绝访问', 'Access denied']) {
    let calls = 0;
    const result = await searchSearxng({
      baseUrl: 'http://searxng.test',
      input: { query: 'gold', time_range: 'day' },
      fetchImpl: async () => {
        calls++;
        return Response.json({ results: [], number_of_results: 0,
          unresponsive_engines: [['engine', reason]] });
      },
    });
    assert.equal(calls, 1);
    assert.equal(result.attempts, 1);
    assert.equal(result.degraded, true);
    assert.equal(result.retryable, false);
  }
});

test('non-empty search does not retry and forwards unresponsive engines', async () => {
  let calls = 0;
  const result = await searchSearxng({
    baseUrl: 'http://searxng.test',
    input: { query: 'example' },
    fetchImpl: async () => {
      calls++;
      return { ok: true, json: async () => ({ results: [{ title: 'One', url: 'https://example.com/one', content: 'Text' }], unresponsive_engines: [] }) };
    },
  });

  assert.equal(calls, 1);
  assert.equal(result.attempts, 1);
  assert.deepEqual(result.unresponsive_engines, []);
  assert.equal(result.stages_ms.search_retry_ms, undefined);
});

test('fallback diagnostics do not inherit failures when the selected response omits them', async () => {
  const bodies = [
    { results: [], unresponsive_engines: [['google', 'timeout']] },
    { results: [{ title: 'Selected', url: 'https://example.com/selected', content: 'Selected evidence' }] },
  ];
  const result = await searchSearxng({
    baseUrl: 'http://searxng.test',
    input: { query: 'example' },
    fetchImpl: async () => ({ ok: true, json: async () => bodies.shift() }),
  });

  assert.equal(result.attempts, 2);
  assert.equal(result.results[0].title, 'Selected');
  assert.equal(Object.hasOwn(result, 'unresponsive_engines'), false);
});

test('backend HTTP errors retain a typed search error', async () => {
  await assert.rejects(
    searchSearxng({
      baseUrl: 'http://searxng.test',
      input: { query: 'example' },
      fetchImpl: async () => ({ ok: false, status: 503 }),
    }),
    error => error.kind === 'search_backend_status' && error.httpStatus === 503,
  );
});

test('normal selected engine failures and backend result count are preserved', async () => {
  const { result, requests } = await searchFixture([{
    results: [{ title: 'Gold', url: 'https://example.com/gold', content: 'Evidence', engine: 'bing' }],
    number_of_results: 42,
    unresponsive_engines: [['google', 'timeout'], ['brave', 'blocked']],
  }]);
  assert.equal(requests.length, 1);
  assert.equal(result.attempts, 1);
  assert.equal(result.number_of_results, 42);
  assert.deepEqual(result.unresponsive_engines, [['google', 'timeout'], ['brave', 'blocked']]);
});

test('normal selected response may omit engine diagnostics', async () => {
  const { result } = await searchFixture([{
    results: [{ title: 'Gold', url: 'https://example.com/gold', content: 'Evidence' }],
  }]);
  assert.equal(result.number_of_results, 1);
  assert.equal(Object.hasOwn(result, 'unresponsive_engines'), false);
});

test('an empty selected diagnostic array clears discarded engine failures', async () => {
  const { result } = await searchFixture([
    { results: [], unresponsive_engines: [['google', 'timeout']] },
    { results: [{ title: 'Gold', url: 'https://example.com/gold', content: 'Evidence' }], unresponsive_engines: [] },
  ]);
  assert.equal(result.attempts, 2);
  assert.deepEqual(result.unresponsive_engines, []);
});

test('fallback preserves query, explicit engines, categories, language and page', async () => {
  const { result, requests } = await searchFixture([
    { results: [] },
    { results: [{ title: 'Gold', url: 'https://example.com/gold', content: 'Evidence' }], number_of_results: 42 },
  ], { query: 'gold & 银价', categories: 'news', engines: 'google,bing', language: 'zh-CN', time_range: 'year', page: 3 });
  assert.deepEqual(requests.map(url => url.pathname), ['/search', '/search']);
  assert.deepEqual(Object.fromEntries(requests[0].searchParams), {
    q: 'gold & 银价', format: 'json', categories: 'news', engines: 'google,bing', language: 'zh-CN', time_range: 'year', pageno: '3',
  });
  assert.deepEqual(Object.fromEntries(requests[1].searchParams), {
    q: 'gold & 银价', format: 'json', categories: 'news', engines: 'google,bing', language: 'zh-CN', pageno: '3',
  });
  assert.equal(result.number_of_results, 42);
  assert.equal(typeof result.stages_ms.search_ms, 'number');
  assert.equal(typeof result.stages_ms.search_retry_ms, 'number');
});

test('two empty searches stop after one fallback and retain selected diagnostics', async () => {
  const { result, requests } = await searchFixture([
    { results: [], unresponsive_engines: [['google', 'timeout']] },
    { results: [], unresponsive_engines: [['bing', 'blocked']] },
  ]);
  assert.equal(requests.length, 2);
  assert.equal(result.attempts, 2);
  assert.deepEqual(result.results, []);
  assert.equal(result.number_of_results, 0);
  assert.deepEqual(result.unresponsive_engines, [['bing', 'blocked']]);
});

test('search deduplicates URL evidence before applying the 20-result cap', async () => {
  const { result, requests } = await searchFixture([{
    results: [
      { title: 'Short', url: 'https://example.com/0?utm_source=search#snippet', content: 'Short' },
      ...Array.from({ length: 23 }, (_, index) => ({ title: `Result ${index}`, url: `https://example.com/${index}`, content: 'Fuller evidence from the publisher', engine: 'bing' })),
    ],
    number_of_results: 123,
  }]);
  assert.equal(requests.length, 1);
  assert.equal(result.results.length, 20);
  assert.equal(result.number_of_results, 123);
  assert.equal(result.results[0].url, 'https://example.com/0');
  assert.equal(result.results[0].title, 'Result 0');
  assert.equal(result.results.at(-1).url, 'https://example.com/19');
  assert.equal(result.results[0].source.host, 'example.com');
  assert.equal(result.results[0].retrieved_at, result.results[0].temporal_evidence.at(-1).value);
});

for (const results of [undefined, null, { unexpected: true }]) {
  test(`a malformed ${results === undefined ? 'missing' : results === null ? 'null' : 'object'} results field triggers the existing fallback`, async () => {
    const { result, requests } = await searchFixture([
      { results, unresponsive_engines: [['google', 'timeout']] },
      { results: [{ title: 'Selected', url: 'https://example.com/selected', content: 'Selected evidence' }], unresponsive_engines: [] },
    ]);
    assert.equal(requests.length, 2);
    assert.equal(result.results[0].title, 'Selected');
    assert.deepEqual(result.unresponsive_engines, []);
  });
}

test('malformed selected results normalize to an empty list without another retry', async () => {
  const { result } = await searchFixture([
    { results: [] },
    { results: { unexpected: true }, unresponsive_engines: [['bing', 'blocked']] },
  ]);
  assert.equal(result.attempts, 2);
  assert.deepEqual(result.results, []);
  assert.equal(result.number_of_results, 0);
  assert.deepEqual(result.unresponsive_engines, [['bing', 'blocked']]);
});

test('invalid backend JSON fails rather than falling back to apparent success', async () => {
  const parseError = new SyntaxError('invalid backend JSON');
  let calls = 0;
  await assert.rejects(searchSearxng({
    baseUrl: 'http://searxng.test',
    input: { query: 'example' },
    fetchImpl: async () => {
      calls++;
      return { ok: true, json: async () => { throw parseError; } };
    },
  }), error => error === parseError);
  assert.equal(calls, 1);
});

test('a failed fallback retains its HTTP error instead of returning the discarded empty response', async () => {
  let calls = 0;
  await assert.rejects(searchSearxng({
    baseUrl: 'http://searxng.test',
    input: { query: 'example' },
    fetchImpl: async () => ++calls === 1
      ? { ok: true, json: async () => ({ results: [] }) }
      : { ok: false, status: 503 },
  }), error => error.kind === 'search_backend_status' && error.httpStatus === 503);
  assert.equal(calls, 2);
});

test('initial search and fallback share one caller deadline and cancellation', async () => {
  const controller = new AbortController();
  const deadline = new Error('shared search deadline');
  const signals = [];
  await assert.rejects(searchSearxng({
    baseUrl: 'http://searxng.test',
    input: { query: 'example', time_range: 'day' },
    signal: controller.signal,
    fetchImpl: async (_url, { signal }) => {
      signals.push(signal);
      if (signals.length === 1) return { ok: true, json: async () => ({ results: [] }) };
      return new Promise((resolve, reject) => {
        signal.addEventListener('abort', () => reject(signal.reason), { once: true });
        controller.abort(deadline);
      });
    },
  }), error => error === deadline);
  assert.deepEqual(signals, [controller.signal, controller.signal]);
});

test('opt-in deadline aborts free recall transport without aborting the caller', async () => {
  for (const configuration of [{ evidencePolicy: 'spec82_page_only' }, { providerRouting: { active: true } }]) {
    const controller = new AbortController();
    let fetchSignal;
    const keepAlive = sleep(80);
    await assert.rejects(searchSearxng({
      baseUrl: 'http://searxng.test', input: { query: 'example' },
      ...configuration, signal: controller.signal, searchTimeoutMs: 30,
      fetchImpl: async (_url, { signal }) => {
        fetchSignal = signal;
        return new Promise((resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }));
      },
    }), error => error.kind === 'timeout');
    assert.equal(fetchSignal.aborted, true);
    assert.equal(controller.signal.aborted, false);
    await keepAlive;
  }
});

test('opt-in recall and fallback retain observable caller cancellation and its reason', async () => {
  const controller = new AbortController();
  const reason = new Error('caller canceled search');
  const signals = [];
  await assert.rejects(searchSearxng({
    baseUrl: 'http://searxng.test', input: { query: 'example' },
    evidencePolicy: 'spec82_page_only', signal: controller.signal,
    fetchImpl: async (_url, { signal }) => {
      signals.push(signal);
      if (signals.length === 1) return { ok: true, json: async () => ({ results: [] }) };
      controller.abort(reason);
      signal.throwIfAborted();
    },
  }), error => error === reason);
  assert.equal(signals.length, 2);
  assert.equal(signals[0], signals[1]);
  assert.notEqual(signals[0], controller.signal);
  assert.equal(signals.every(signal => signal.aborted && signal.reason === reason), true);
});

test('elapsed total deadline refuses fallback even before the abort timer is delivered', async () => {
  const controller = new AbortController();
  let calls = 0;
  await assert.rejects(searchSearxng({
    baseUrl: 'http://searxng.test', input: { query: 'example' }, evidencePolicy: 'spec82_page_only',
    signal: controller.signal, searchTimeoutMs: 20,
    fetchImpl: async () => {
      calls++;
      const until = performance.now() + 50;
      while (performance.now() < until) { /* Delay timer delivery during free recall. */ }
      return { ok: true, json: async () => ({ results: [] }) };
    },
  }), error => error.kind === 'timeout');
  assert.equal(calls, 1, 'the elapsed free-recall budget cannot admit a fallback fetch');
  assert.equal(controller.signal.aborted, false);
});

test('opt-in deadline closes a stalled native HTTP recall socket', { timeout: 5000 }, async t => {
  const controller = new AbortController();
  let fetchSignal;
  let observedRequest = false;
  let closed;
  const socketClosed = new Promise(resolve => { closed = resolve; });
  const server = createServer(request => {
    observedRequest = true;
    request.socket.once('close', closed);
    // Leave the actual HTTP response stalled until native fetch is canceled.
  });
  const { url } = await listenHttp(server);
  t.after(() => { server.closeAllConnections(); return new Promise(resolve => server.close(resolve)); });
  await assert.rejects(searchSearxng({
    baseUrl: url, input: { query: 'example' },
    evidencePolicy: 'spec82_page_only', signal: controller.signal, searchTimeoutMs: 1000,
    fetchImpl: (url, options) => { fetchSignal = options.signal; return fetch(url, options); },
  }), error => error.kind === 'timeout');
  assert.equal(observedRequest, true);
  assert.equal(fetchSignal.aborted, true);
  assert.equal(controller.signal.aborted, false);
  assert.equal(await Promise.race([socketClosed.then(() => true), sleep(1500).then(() => false)]), true);
});

test('garbage error-page results are filtered out and reported with reasons', async () => {
  const { result } = await searchFixture([{
    results: [
      { title: '403 - Operations too frequent', url: 'https://www.moomoo.com/403', content: '', engine: 'yandex' },
      { title: 'z9xx.com', url: 'https://z9xx.com', content: '', engine: 'yandex' },
      { title: '英伟达最新行情', url: 'https://example.com/news/2026/10/02/nvda', content: '正文', engine: 'yandex' },
    ],
    number_of_results: 3,
  }]);
  assert.equal(result.filtered_out, 2);
  assert.deepEqual(result.filtered_reasons, { http_error_page: 1, empty_result: 1 });
  assert.deepEqual(result.results.map(item => item.title), ['英伟达最新行情']);
});

test('quality filtering can be disabled per call or via the environment', async () => {
  const body = () => ({ results: [{ title: '404 Not Found', url: 'https://example.org/missing', content: '' }], number_of_results: 1 });
  const raw = await searchSearxng({
    baseUrl: 'http://searxng.test',
    input: { query: 'example' },
    fetchImpl: async () => ({ ok: true, json: async () => body() }),
    qualityFilter: false,
  });
  assert.equal(raw.filtered_out, 0);
  assert.equal(raw.results.length, 1);

  const previous = process.env.WAG_SEARCH_QUALITY_FILTER;
  process.env.WAG_SEARCH_QUALITY_FILTER = 'off';
  try {
    const relaxed = await searchSearxng({
      baseUrl: 'http://searxng.test',
      input: { query: 'example' },
      fetchImpl: async () => ({ ok: true, json: async () => body() }),
    });
    assert.equal(relaxed.filtered_out, 0);
    assert.equal(relaxed.results.length, 1);
  } finally {
    if (previous === undefined) delete process.env.WAG_SEARCH_QUALITY_FILTER;
    else process.env.WAG_SEARCH_QUALITY_FILTER = previous;
  }
});

test('responses without a requested time_range carry no temporal annotation', async () => {
  const { result } = await searchFixture([{ results: [{ title: 'One', url: 'https://example.org/one', content: 'Text' }] }]);
  for (const key of ['time_range', 'time_range_applied', 'time_range_enforced', 'time_range_note']) {
    assert.equal(Object.hasOwn(result, key), false, key);
  }
  assert.equal(result.filtered_out, 0);
  assert.deepEqual(result.filtered_reasons, {});
});

test('time_range day is proven enforced when every result is recent', async () => {
  const recent = new Date(Date.now() - 3_600_000).toISOString();
  const { result } = await searchFixture([{
    results: [{ title: 'Fresh', url: 'https://example.org/news/fresh', content: 'body', engine: 'yandex', publishedDate: recent }],
  }], { query: '英伟达', time_range: 'day' });
  assert.equal(result.time_range, 'day');
  assert.equal(result.time_range_applied, true);
  assert.equal(result.time_range_enforced, true);
  assert.equal(result.time_range_note, null);
  assert.equal(result.results[0].time_range_status, 'within');
});

test('time_range day is annotated when results fall outside or have no date', async () => {
  const recent = new Date(Date.now() - 3_600_000).toISOString();
  const { result } = await searchFixture([{
    results: [
      { title: 'Fresh', url: 'https://example.org/fresh', content: 'body', engine: 'yandex', publishedDate: recent },
      { title: 'Stale', url: 'https://example.org/stale', content: 'body', engine: 'yandex', publishedDate: '2026-02-10' },
      { title: 'Undated', url: 'https://example.org/undated', content: 'body', engine: 'yandex' },
    ],
  }], { query: '英伟达', time_range: 'day' });
  assert.equal(result.time_range_applied, true);
  assert.equal(result.time_range_enforced, false);
  assert.deepEqual(result.results.map(item => item.time_range_status), ['within', 'outside', 'unverified']);
  assert.match(result.time_range_note, /1 result\(s\) fall outside the window and 1 are not proven within it/);
});

test('a relaxed retry that drops time_range is reported as not applied', async () => {
  const recent = new Date(Date.now() - 3_600_000).toISOString();
  const { result, requests } = await searchFixture([
    { results: [] },
    { results: [{ title: 'Fresh', url: 'https://example.org/fresh', content: 'body', engine: 'yandex', publishedDate: recent }] },
  ], { query: '英伟达', time_range: 'day' });
  assert.equal(result.attempts, 2);
  assert.deepEqual(requests.map(url => url.searchParams.has('time_range')), [true, false]);
  assert.equal(result.time_range, 'day');
  assert.equal(result.time_range_applied, false);
  assert.equal(result.time_range_enforced, false);
  assert.match(result.time_range_note, /empty-result retry dropped it/);
  assert.equal(result.results[0].time_range_status, 'within');
});

test('image category selects the separately configured image engine pool', () => {
  assert.equal(selectEngineLayer({ categories: 'images' }), 'images');
  assert.equal(selectEngineLayer({ categories: 'general,images' }), 'images');
  assert.equal(selectEngineLayer({ categories: 'news' }), 'news');
  assert.equal(selectEngineLayer({ categories: 'images', time_range: 'day' }), 'images');
});

test('image queries never fall back to local or paid providers or retry empty recalls', async () => {
  let calls = 0;
  const options = { baseUrl: 'http://searxng.test', input: { query: 'report', categories: 'images', time_range: 'day' },
    evidencePolicy: 'spec82_page_only', enginePools: { images: ['artic'] },
    localIndex: assert.fail, providerRouting: { active: true, search: assert.fail },
    fetchImpl: async () => { calls++; return Response.json({ results: [] }); } };
  const reply = await searchSearxng(options);
  assert.deepEqual(reply.results, []);
  await assert.rejects(searchSearxng({ ...options, enginePools: {} }), /no image engines/);
  await assert.rejects(searchSearxng({ ...options, enginePools: {},
    input: { ...options.input, engines: 'yandex' } }), /no image engines/);
  await assert.rejects(searchSearxng({ ...options, input: { ...options.input, engines: 'artic' },
    engineHealth: { shouldSkip: () => true } }), /no available engines/);
  assert.equal(calls, 1);
});

test('reviewed text searches cannot re-enable cooling engines by pinning names or categories', async t => {
  const previous = process.env.WAG_SEARCH_REVIEWED_ONLY;
  process.env.WAG_SEARCH_REVIEWED_ONLY = '1';
  t.after(() => {
    if (previous === undefined) delete process.env.WAG_SEARCH_REVIEWED_ONLY;
    else process.env.WAG_SEARCH_REVIEWED_ONLY = previous;
  });
  const engineHealth = createEngineHealth();
  engineHealth.recordFailure('yandex', 'timeout');
  const options = { baseUrl: 'http://searxng.test', engineHealth,
    input: { query: 'report', engines: 'YANDEX' }, fetchImpl: assert.fail };
  await assert.rejects(searchSearxng(options), /no available engines/);
  for (const input of [{ categories: 'news' }, { time_range: 'day' }, { categories: 'news', engines: 'yandex,chinaso news' }]) {
    await assert.rejects(searchSearxng({ ...options, input: { ...options.input, ...input } }), /outside reviewed/);
  }
  for (const input of [{}, { categories: 'news' }, { time_range: 'day' }]) {
    await assert.rejects(searchSearxng({ ...options, enginePools: {}, input: { query: 'report', ...input } }),
      /no reviewed engines/);
  }
  const reply = await searchSearxng({ ...options, input: { ...options.input, categories: 'news', engines: 'CHINASO NEWS' },
    fetchImpl: async url => {
      const params = new URL(url).searchParams;
      assert.equal(params.has('categories'), false);
      assert.equal(params.get('engines'), 'chinaso news');
      return Response.json({ results: [{ url: 'https://example.org/', engine: 'chinaso news', title: 'Report' }] });
    } });
  assert.deepEqual(reply.engine_pool.engines, ['chinaso news']);
  const foreign = { engine: 'other', title: 'Other', url: 'https://example.org/' };
  const selected = { ...foreign, engine: 'yandex' };
  const empty = nativeStatus('complete', [{ engine: 'yandex', category: 'general', status: 'admitted',
    outcome: 'empty', reservations: 1, connection_attempts: 1, http_attempts: 1, result_count: 0, elapsed_s: 0.1 }]);
  for (const body of [{ results: [selected, foreign] }, { results: [selected], outbound_protection: empty }]) {
    await assert.rejects(searchSearxng({ ...options, engineHealth: createEngineHealth(),
      fetchImpl: async () => Response.json(body) }),
    { kind: 'outbound_protection_refused', blockedReason: 'provenance_error', retryable: false });
  }
});
