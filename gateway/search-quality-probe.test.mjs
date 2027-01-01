import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { auditSupply, runSearchBatch, mergeSupplyReports } from './search-quality-probe.mjs';
import { buildCandidateReadFromToolResult, buildCandidateReadRecord, buildSearchEvidenceRecord, checkUtf8Echo, planSearchReadUrls, PROBE_READ_HARD_CAP, runCandidateReads, selectCandidateReads, summarizeProbe, withTimeout } from './search-quality-probe.mjs';

const moduleDir = path.dirname(fileURLToPath(import.meta.url));

test('probe retains only known empty-result diagnostics for empty result lists', () => {
  const probe = (reason, results = []) => buildSearchEvidenceRecord({ params: { query: 'museum' },
    response: { query: 'museum', results, zero_result_reason: reason } });
  assert.equal(probe('no_engine_admitted').zero_result_reason, 'no_engine_admitted');
  assert.equal(Object.hasOwn(probe('private backend text'), 'zero_result_reason'), false);
  assert.equal(Object.hasOwn(probe('upstream_empty', [{}]), 'zero_result_reason'), false);
});

test('coverage separates releases, excluded hours, refusals and missing intervals', () => {
  const hour = h => '2026-12-20T' + h + ':00:00.000Z';
  const identity = { artifact_digest: 'a'.repeat(64), registry_digest: 'b'.repeat(64), config_digest: 'c'.repeat(64) };
  const source = { engine: 'bing', category: 'general' };
  const row = (trace_id, h, patch = {}, status = 'admitted') => ({
    trace_id, started_at: hour(h), params: { query: 'private' },
    outbound_protection: { ...identity, ...patch, engines: [{ ...source, status, outcome: 'captcha', connection_attempts: 1 }] },
  });
  const report = { gateway_host: 'fixture', probe: 'wag-search-quality-probe', searches: [
    row('1', '12', {}, 'refused'), row('2', '10'), row('3', '10', { artifact_digest: 'd'.repeat(64) }),
    row('4', '10', { registry_digest: 'e'.repeat(64) }), row('5', '14')] };
  const { params_sha256 } = mergeSupplyReports([report]).queries[0];
  const series = { ...source, ...identity, params_sha256 };
  const plan = { gateway_host: 'fixture', start: hour('09'), end: hour('14'), series: [series] };
  const result = auditSupply(plan, [report], false);
  assert.equal(result.excluded_buckets, 3);
  assert.equal(result.expected_hours_per_series, 5);
  const [entry] = result.series;
  assert.equal(entry.attempted_hours, 1);
  assert.equal(entry.no_confirmed_attempt_hours, 1);
  assert.equal(entry.hourly[0].captcha_rate, 1);
  assert.equal(entry.hourly[1].success_rate, null);
  assert.equal(entry.missing_hours, 3);
  assert.deepEqual(entry.missing, ['09', '11', '13'].map((h, i) => ({ start: hour(h), end: hour(10 + i * 2) })));
  assert.equal(JSON.stringify(result).includes('private'), false);
  assert.equal(auditSupply(plan, [], false).series[0].missing_hours, 5);
  for (const patch of [{ gateway_host: 'elsewhere' }, { end: plan.start }, { series: [series, series] },
    { series: [{ ...series, registry_digest: null }] }, { start: '2026-12-20T09:01:00.000Z' }]) {
    assert.throws(() => auditSupply({ ...plan, ...patch }, [report], false), /Invalid|Incompatible/);
  }
});

test('checkUtf8Echo detects mangled CJK query echoes', () => {
  assert.equal(checkUtf8Echo('全球 市场 最新 新闻', '全球 市场 最新 新闻'), true);
  assert.equal(checkUtf8Echo('全球 市场 最新 新闻', 'å…¨çƒ å¸‚åœº'), false);
  assert.equal(checkUtf8Echo('x', undefined), false);
  assert.equal(checkUtf8Echo(null, 'x'), false);
});

test('buildSearchEvidenceRecord preserves full temporal evidence, not only published_at', () => {
  const params = { query: '全球 市场 最新 新闻', language: 'zh-CN', time_range: 'day', time_window_strict: true };
  const record = buildSearchEvidenceRecord({
    traceId: 'trace-1',
    params,
    response: {
      trace_id: 'trace-1',
      query: '全球 市场 最新 新闻',
      number_of_results: 2,
      time_range: 'day',
      time_range_applied: true,
      time_range_enforced: false,
      time_range_note: 'note',
      time_window_strict: true,
      filtered_out: 1,
      filtered_reasons: { http_error_page: 1 },
      results: [
        {
          title: 'News', url: 'https://example.org/a', engine: 'quark', category: 'news',
          provider: 'searxng', providers: ['searxng'], date_level: 'E4', state: 'claimed',
          cluster_representative: false, spec82_evidence: { status: 'claimed' },
          published_at: '2026-10-08T05:58:00.000Z', published_on: '2026-10-08', precision: 'instant',
          retrieved_at: '2026-10-09T00:00:01.000Z', time_range_status: 'within',
          source: { url: 'https://example.org/a', host: 'example.org', search_engine: 'quark' },
          temporal_evidence: [{ kind: 'published_at', value: '2026-10-08T05:58:00.000Z', on: '2026-10-08', precision: 'instant', source: 'searxng.result.publishedDate' }],
        },
        { title: 'Undated', url: 'https://example.org/b', engine: 'yandex', published_at: null, published_on: null, temporal_evidence: [{ kind: 'retrieved_at', value: '2026-10-09T00:00:01.000Z', source: 'gateway.clock' }] },
      ],
    },
  });
  assert.equal(record.trace_id, 'trace-1');
  assert.deepEqual(record.params, params);
  assert.equal(record.query_echo_ok, true);
  assert.equal(record.time_window_strict, true);
  assert.equal(record.results[0].engine, 'quark');
  assert.equal(record.results[0].provider, 'searxng');
  assert.equal(record.results[0].cluster_representative, false);
  assert.equal(record.results[0].date_level, 'E4');
  assert.equal(record.results[0].state, 'claimed');
  assert.equal(record.results[0].spec82_evidence.status, 'claimed');
  assert.equal(record.results[1].cluster_representative, null);
  assert.equal(record.results[0].published_on, '2026-10-08');
  assert.equal(record.results[0].time_range_status, 'within');
  assert.equal(record.results[0].temporal_evidence[0].source, 'searxng.result.publishedDate');
  assert.equal(record.results[1].engine, 'yandex');
  assert.equal(record.results[1].temporal_evidence[0].source, 'gateway.clock');
});

test('summarizeProbe counts complete denominators and echo mismatches', () => {
  const searches = [
    { query_echo_ok: true, results: [
      { temporal_evidence: [{ kind: 'published_at', source: 'searxng.result.publishedDate', value: '2026-10-08T00:00:00.000Z' }], published_on: '2026-10-08', time_range_status: 'within' },
      { temporal_evidence: [{ kind: 'retrieved_at', value: '2026-10-09T00:00:00.000Z' }], published_on: null, time_range_status: 'unverified' },
    ] },
    { query_echo_ok: false, results: [{ temporal_evidence: [], published_on: '2020-01-01', time_range_status: 'outside' }] },
  ];
  const summary = summarizeProbe(searches, []);
  assert.equal(summary.searches, 2);
  assert.equal(summary.results_total, 3);
  assert.equal(summary.results_with_publisher_instant, 0);
  assert.equal(summary.results_with_search_metadata_instant, 1);
  assert.equal(summary.results_with_published_on, 2);
  assert.equal(summary.results_time_range_within, 1);
  assert.equal(summary.results_time_range_outside, 1);
  assert.equal(summary.results_time_range_unverified, 1);
  assert.equal(summary.query_echo_mismatches, 1);
});

test('the probe refuses to run without a gateway token', async () => {
  const child = spawn(process.execPath, [path.join(moduleDir, 'search-quality-probe.mjs')], {
    env: { ...process.env, GATEWAY_TOKEN: '' },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let stderr = '';
  child.stderr.on('data', chunk => { stderr += chunk; });
  const code = await new Promise(resolve => child.once('exit', resolve));
  assert.notEqual(code, 0, 'the probe must exit non-zero without a token');
  assert.match(stderr, /GATEWAY_TOKEN is required/);
});

test('selectCandidateReads bounds the budget, dedupes and keeps the full denominator', () => {
  const candidates = [
    { url: 'https://a/', label: 'relevant' },
    { url: 'https://b/', label: 'relevant' },
    { url: 'https://c/', label: 'negative' },
    { url: 'ftp://d/', label: 'relevant' },
    { url: 'https://a/', label: 'relevant' },
  ];
  const { budget, planned, toRead, unread } = selectCandidateReads(candidates, 2);
  assert.equal(budget, 2);
  assert.equal(planned, 2);
  assert.deepEqual(toRead.map(c => c.url), ['https://a/', 'https://b/']);
  assert.deepEqual(unread.map(c => c.url), ['https://c/', 'ftp://d/', 'https://a/']);
});

test('selectCandidateReads never exceeds the hard cap and reads nothing at a zero budget', () => {
  const many = Array.from({ length: 30 }, (_, index) => ({ url: `https://host/${index}`, label: 'relevant' }));
  assert.equal(selectCandidateReads(many, 999).planned, PROBE_READ_HARD_CAP);
  const none = selectCandidateReads(many, 0);
  assert.equal(none.planned, 0);
  assert.equal(none.unread.length, many.length);
});

test('candidate mode never doubles the read budget by reading search results first', () => {
  const searches = [{ results: [{ url: 'https://a/' }, { url: 'https://b/' }] }];
  // In candidate mode the shared PROBE_MAX_READS budget goes only to the fixed candidates.
  assert.deepEqual(planSearchReadUrls({ results: searches, maxReads: 6, candidateMode: true }), []);
  // Otherwise the search-derived reads still honour the budget, de-duped and hard-capped.
  assert.deepEqual(planSearchReadUrls({ results: searches, maxReads: 6 }), ['https://a/', 'https://b/']);
  assert.deepEqual(planSearchReadUrls({ results: searches, maxReads: 0 }), []);
  const many = [{ results: Array.from({ length: 20 }, (_, index) => ({ url: `https://host/${index}` })) }, { results: [{ url: 'https://host/0' }] }];
  assert.equal(planSearchReadUrls({ results: many, maxReads: 99 }).length, PROBE_READ_HARD_CAP);
});

test('candidate reads stay serial: the next read only starts after the previous resolves', async () => {
  let inFlight = 0;
  let maxInFlight = 0;
  await runCandidateReads({
    toRead: [{ url: 'https://a/' }, { url: 'https://b/' }, { url: 'https://c/' }],
    read: async candidate => {
      inFlight += 1;
      maxInFlight = Math.max(maxInFlight, inFlight);
      await new Promise(resolve => setTimeout(resolve, 5));
      inFlight -= 1;
      return { record: { url: candidate.url, read_status: 'read_ok', ok: true }, timedOut: false };
    },
  });
  assert.equal(maxInFlight, 1, 'reads must never overlap');
});

test('a timed-out candidate read stops the batch instead of stacking in-flight reads', async () => {
  const calls = [];
  const records = await runCandidateReads({
    toRead: [{ url: 'https://a/' }, { url: 'https://b/' }, { url: 'https://c/' }],
    read: candidate => {
      calls.push(candidate.url);
      if (candidate.url === 'https://b/') {
        return Promise.resolve({ record: { url: candidate.url, read_status: 'read_failure', ok: false, error: 'web_read timed out after 20000ms' }, timedOut: true });
      }
      return Promise.resolve({ record: { url: candidate.url, read_status: 'read_ok', ok: true }, timedOut: false });
    },
  });
  assert.deepEqual(calls, ['https://a/', 'https://b/'], 'no read is issued after the timeout');
  assert.equal(records['https://a/'].read_status, 'read_ok');
  assert.equal(records['https://b/'].read_status, 'read_failure');
  assert.equal(records['https://c/'], undefined, 'the remaining candidate stays unread, never issued');
});

test('withTimeout cancels the in-flight call on timeout and leaves a completed call untouched', async () => {
  const timedOutController = new AbortController();
  await assert.rejects(
    withTimeout(new Promise(() => {}), 10, 'web_read', timedOutController),
    /timed out after 10ms/,
  );
  assert.equal(timedOutController.signal.aborted, true, 'the orphaned request must be aborted, not left running');
  const okController = new AbortController();
  assert.equal(await withTimeout(Promise.resolve('done'), 50, 'web_read', okController), 'done');
  assert.equal(okController.signal.aborted, false, 'a completed call is never cancelled');
});

test('buildCandidateReadRecord preserves the complete raw payload and never promotes a failure', () => {
  const response = {
    trace_id: 'trace-read',
    url: 'https://a/',
    published_at: '2026-10-08T00:00:00.000Z',
    published_on: '2026-10-08',
    precision: 'instant',
    retrieved_at: '2026-10-09T00:00:00.000Z',
    temporal_evidence: [{ kind: 'published_at', value: '2026-10-08T00:00:00.000Z', source: 'html.meta[x]' }],
    markdown: 'article body',
  };
  const ok = buildCandidateReadRecord({ candidate: { url: 'https://a/', label: 'relevant' }, url: 'https://a/', response });
  assert.equal(ok.read_status, 'read_ok');
  assert.equal(ok.ok, true);
  assert.equal(ok.precision, 'instant');
  assert.equal(ok.raw.markdown, 'article body', 'the full raw MCP payload must be preserved');
  const failed = buildCandidateReadRecord({ candidate: { url: 'https://b/' }, url: 'https://b/', error: new Error('web_read timed out after 20000ms') });
  assert.equal(failed.read_status, 'read_failure');
  assert.equal(failed.ok, false);
  assert.match(failed.error, /timed out/);
  assert.equal(failed.raw, undefined);
});

test('buildCandidateReadFromToolResult never counts an MCP isError read as read_ok', () => {
  // Real production shape (FT): the lightweight path returns HTTP 403, the read falls back to the
  // renderer and ends at HTTP 502 `render_fallback_failed`. MCP returns HTTP 200 with `isError: true`
  // and a typed error payload — the probe must record a read failure, not a successful read.
  const result = {
    isError: true,
    content: [{
      type: 'text',
      text: JSON.stringify({
        error: { kind: 'render_backend_status', message: 'renderer returned HTTP 502' },
        http_status: 502,
        blocked_reason: 'render_fallback_failed',
        renderer: 'crawl4ai',
        render_fallback: { from: 'lightweight', reason: 'upstream_forbidden', http_status: 403 },
        trace_id: 'trace-ft',
      }),
    }],
  };
  const record = buildCandidateReadFromToolResult({ candidate: { url: 'https://ft.example/a', label: 'relevant' }, result });
  assert.equal(record.read_status, 'read_failure');
  assert.equal(record.ok, false);
  assert.match(record.error, /render_fallback_failed/);
  // No publisher time is credited from a failed read.
  assert.equal(record.published_at, undefined);
  // The complete raw MCP payload is preserved even on a failure.
  assert.equal(record.raw.blocked_reason, 'render_fallback_failed');
  assert.equal(record.raw.http_status, 502);
  assert.equal(record.raw.render_fallback.http_status, 403);
});

test('buildCandidateReadFromToolResult still counts a clean 2xx payload as read_ok', () => {
  const result = {
    isError: false,
    content: [{
      type: 'text',
      text: JSON.stringify({
        http_status: 200, blocked_reason: null,
        published_at: '2026-10-08T00:00:00.000Z', published_on: '2026-10-08', precision: 'instant',
        temporal_evidence: [{ kind: 'published_at', value: '2026-10-08T00:00:00.000Z', source: 'html.meta[x]' }],
        markdown: 'body',
      }),
    }],
  };
  const record = buildCandidateReadFromToolResult({ candidate: { url: 'https://ok.example/a', label: 'relevant' }, result });
  assert.equal(record.read_status, 'read_ok');
  assert.equal(record.ok, true);
  assert.equal(record.precision, 'instant');
  assert.equal(record.raw.markdown, 'body');
});

test('buildCandidateReadRecord treats a typed error payload or a non-2xx status as a failure', () => {
  const typed = buildCandidateReadRecord({
    candidate: { url: 'https://a/' }, url: 'https://a/',
    response: { error: { kind: 'upstream_forbidden' }, http_status: 403, blocked_reason: 'upstream_forbidden' },
  });
  assert.equal(typed.read_status, 'read_failure');
  assert.equal(typed.ok, false);
  const statusOnly = buildCandidateReadRecord({ candidate: { url: 'https://b/' }, url: 'https://b/', response: { http_status: 403 } });
  assert.equal(statusOnly.read_status, 'read_failure');
  const blockedOnly = buildCandidateReadRecord({ candidate: { url: 'https://c/' }, url: 'https://c/', response: { blocked_reason: 'egress_proxy_blocked' } });
  assert.equal(blockedOnly.read_status, 'read_failure');
});

test('the shipped candidate fixture parses and pins a labelled recent source sample', () => {
  const fixture = JSON.parse(fs.readFileSync(path.join(moduleDir, 'fixtures', 'search-quality-candidates.json'), 'utf8'));
  assert.ok(Array.isArray(fixture.candidates) && fixture.candidates.length >= 5);
  assert.ok(fixture.candidates.every(c => /^https?:\/\//.test(c.url) && ['relevant', 'negative'].includes(c.label)));
  assert.ok(fixture.candidates.some(c => c.url.includes('theguardian.com') && /recent source sample/i.test(c.note)));
});

test('the probe still refuses to run without a token even in candidate mode', async () => {
  const child = spawn(process.execPath, [path.join(moduleDir, 'search-quality-probe.mjs')], {
    env: { ...process.env, GATEWAY_TOKEN: '', PROBE_CANDIDATES: path.join(moduleDir, 'fixtures', 'search-quality-candidates.json') },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let stderr = '';
  child.stderr.on('data', chunk => { stderr += chunk; });
  const code = await new Promise(resolve => child.once('exit', resolve));
  assert.notEqual(code, 0);
  assert.match(stderr, /GATEWAY_TOKEN is required/);
});

test('ambiguous MCP envelopes stop both searches and reads without recording untrusted content', async () => {
  const value = { query: 'q', results: [], markdown: 'private' };
  const text = { type: 'text', text: JSON.stringify(value) };
  for (const result of [
    { content: [text], structuredContent: { error: { kind: 'outbound_protection_refused' } } },
    { content: [text], isError: 'false' },
    { content: [text, { type: 'image' }] },
    { content: [text, { type: 'text', text: '' }] },
    ...['null', '[]', '1', '"private"', 'private', '{"markdown":"private","markdown":"other"}']
      .map(body => ({ content: [{ type: 'text', text: body }] })),
  ]) {
    const batch = await runSearchBatch([{ query: 'q' }, { query: 'q' }], async () => result);
    assert.equal(batch.untested, 1);
    assert.equal(batch.searches[0].error_kind, 'invalid_response');
    const records = await runCandidateReads({
      toRead: [{ url: 'https://a/' }, { url: 'https://b/' }],
      read: async candidate => ({ record: buildCandidateReadFromToolResult({ candidate, result }) }),
    });
    assert.deepEqual(Object.keys(records), ['https://a/']);
    assert.equal(records['https://a/'].error, 'Invalid MCP tool response');
    assert.ok(!JSON.stringify({ records, batch }).includes('private'));
  }
  for (const result of [{ content: [text] }, { content: [text], isError: false,
    structuredContent: { markdown: 'private', results: [], query: 'q' } }]) {
    assert.equal((await runSearchBatch([{ query: 'q' }], async () => result)).stopped, false);
    assert.equal(buildCandidateReadFromToolResult({ candidate: { url: 'https://a/' }, result }).ok, true);
  }
});

test('markdown reads require a body and consistent optional success statuses', () => {
  const candidate = { url: 'https://a/' };
  for (const response of [{}, { markdown: ' ' }, { markdown: 1 },
    ...[null, 0, 199, 200.1, '200', 301, 403, 600].map(status => ({ markdown: 'body', status })),
    { markdown: 'body', http_status: 200, status: 201 }]) {
    const record = buildCandidateReadRecord({ candidate, response });
    assert.equal(record.ok, false);
    assert.deepEqual(record.raw, response);
  }
  const response = { markdown: 'body', http_status: 200, status: 200 };
  assert.equal(buildCandidateReadRecord({ candidate, response }).ok, true);
});

test('a limited read stops all following candidates and leaves them unread', async () => {
  for (const raw of [{ http_status: 429 }, { error: { kind: 'lock_busy' } }, { blocked_reason: 'captcha' },
    { error: { kind: 'access_denied' } }, { blocked_reason: 'access_denied' },
    { markdown: 'body', http_status: 200, status: 429 }, { blocked_reason: 'lock_busy' },
    { blocked_reason: 'upstream_rate_limited' }, { render_fallback: { http_status: 429 }, http_status: 502 },
    { markdown: 'body', outbound_protection: { status: 'refused' } }]) {
    let stopped = false;
    const records = await runCandidateReads({
      toRead: [{ url: 'https://a/' }, { url: 'https://b/' }],
      read: async candidate => ({ record: buildCandidateReadRecord({ candidate, response: raw }) }),
      onStop: () => { stopped = true; },
    });
    assert.equal(stopped, true);
    assert.deepEqual(Object.keys(records), ['https://a/']);
    assert.equal(records['https://a/'].ok, false);
  }
});

test('successful rendering preserves the page but a prior 429 still stops the batch', async () => {
  const response = { markdown: 'body', http_status: 200, render_fallback: { occurred: true, http_status: 429 } };
  const records = await runCandidateReads({
    toRead: [{ url: 'https://a/' }, { url: 'https://b/' }],
    read: async candidate => ({ record: buildCandidateReadRecord({ candidate, response }) }),
  });
  assert.deepEqual(Object.keys(records), ['https://a/']);
  assert.equal(records['https://a/'].ok, true);
  assert.deepEqual(records['https://a/'].raw, response);
});

test('ambiguous protection status stops the probe before another call', async () => {
  const params = { query: 'q' };
  let calls = 0;
  const batch = await runSearchBatch([params, params], async () => {
    calls++;
    const text = '{"query":"q","results":[],"outbound_protection":{"status":"refused","status":"complete"}}';
    return { content: [{ type: 'text', text }] };
  });
  assert.equal(calls, 1);
  assert.equal(batch.stopped, true);
  assert.equal(batch.untested, 1);
  assert.equal(batch.searches[0].error_kind, 'invalid_response');
});

test('pace serial calls only between successful responses and the next request', async () => {
  const events = [];
  const queries = ['a', 'b', 'c'].map(query => ({ query }));
  const call = async ({ query }) => {
    events.push(query);
    const value = { query, results: [], http_status: query === 'b' ? 429 : 200 };
    return { content: [{ type: 'text', text: JSON.stringify(value) }] };
  };
  for (const intervalMs of [-1, 0.5, NaN, Infinity, 2 ** 31]) {
    await assert.rejects(runSearchBatch(queries, call, { intervalMs }), /PROBE_INTERVAL_MS/);
  }
  const result = await runSearchBatch(queries, call, { intervalMs: 12000, wait: async ms => events.push(ms) });
  assert.deepEqual(events, ['a', 12000, 'b']);
  assert.equal(result.untested, 1);
  assert.equal(result.stopped, true);
});

test('stop the batch on a refusal, partial result, rate limit, challenge or transport error', async () => {
  for (const extra of [
    { error: { kind: 'outbound_protection_refused' } },
    { outbound_protection: { status: 'partial' } },
    { unresponsive_engines: [['bing', '暂停服务: 验证码']] },
    { unresponsive_engines: [['bing', '暂停服务: 验证码']], failure_classes: { captcha: 0 } },
    { http_status: 200, status: 429 }, { status: 429 }, { blocked_reason: 'captcha' },
    { provider_attempts: [null] }, { provider_attempts: {} },
    { http_status: 503 }, { failure_classes: { timeout: 1 } }, { unresponsive_engines: [['bing', 'timeout']] },
    { failure_classes: [] }, { unresponsive_engines: [[]] }, { unresponsive_engines: {} },
    ...['timeout', 'budget_exhausted', 'invalid_response', 'rate_limited', 'budget_clock_invalid',
      'budget_clock_regression', 'budget_period_changed', 'budget_storage_error']
      .map(status => ({ provider_attempts: [{ provider: 'baidu', status, secret: 'private' }] })),
    { http_status: 429 }, { retryable: false }, { degraded: true }, null,
  ]) {
    let calls = 0;
    const batch = await runSearchBatch([{ query: 'a' }, { query: 'b' }], async () => {
      calls++;
      if (!extra) throw new Error('private');
      return { content: [{ type: 'text', text: JSON.stringify({ query: 'a', results: [], ...extra }) }] };
    });
    assert.equal(calls, 1);
    assert.equal(batch.stopped, true);
    assert.equal(batch.untested, 1);
    assert.equal(batch.searches.length, 1);
    assert.ok(batch.searches[0].elapsed_ms >= 0);
    assert.ok(!JSON.stringify(batch).includes('private'));
  }
});

test('denied or cooling sources stop the batch even when another source returned results', async () => {
  for (const extra of [{ failure_classes: { access_denied: 1 } }, { failure_classes: { forbidden: 1 } },
    { engine_pool: { source: 'config', engines: ['a'], cooling: ['b'] } }, { engine_pool: { cooling: 'b' } }]) {
    let calls = 0;
    const result = await runSearchBatch([{ query: 'first' }, { query: 'second' }], async () => {
      calls++;
      const value = { query: 'first', results: [{ title: 'x', url: 'https://example.org/x' }],
        ...extra, http_status: 200 };
      return { content: [{ type: 'text', text: JSON.stringify(value) }] };
    });
    assert.equal(calls, 1);
    assert.equal(result.stopped, true);
    assert.equal(result.untested, 1);
    assert.equal(result.searches[0].error_kind, null);
    assert.equal(result.searches[0].results.length, 1);
  }
});

test('unrelated cooldowns leave a healthy selected pool eligible for evaluation', async () => {
  const result = await runSearchBatch([{ query: 'first' }, { query: 'second' }], async ({ query }) => {
    const value = { query, results: [], engine_pool: { source: 'config', engines: ['a'], cooling: [] },
      cooldown_engines: [{ engine: 'b' }] };
    return { content: [{ type: 'text', text: JSON.stringify(value) }] };
  });
  assert.equal(result.stopped, false);
  assert.equal(result.searches.length, 2);
});

test('cooldown audit uses the selected pool and native attempts, excluding new post-search failures', () => {
  const entry = (engine, connection_attempts) => ({ engine, connection_attempts, status: 'admitted', outcome: 'empty' });
  const record = (engines, status = 'complete', selected = ['b']) => buildSearchEvidenceRecord({
    params: { query: 'fixture' }, response: { query: 'fixture', results: [],
      engine_pool: { source: 'config', layer: 'general', engines: selected, cooling: ['a', 'a'], private: 'omit' },
      cooldown_engines: [{ engine: 'b', reason: 'omit' }],
      outbound_protection: engines ? { status, engines } : undefined },
  });
  const rows = [record([entry('b', 1)]), record([entry('a', 0)]), record([entry('a', null)]),
    record([entry('a', 0), entry('a', 1)], 'partial', ['a']), record([entry('b', 1)], 'partial'),
    record([]), record(null), { params: { query: 'fixture' } },
    record([{ ...entry('a', 0), http_attempts: 1 }, { ...entry('a', 0), http_attempts: 2 }]),
    record([{ ...entry('a', 0), http_attempts: 0 }]),
    record([{ ...entry('a', 0), http_attempts: 0 }], 'partial'),
    record([{ ...entry('a', 0), http_attempts: 1 }], 'partial')];
  assert.ok(!JSON.stringify(rows).includes('omit'));
  assert.deepEqual(summarizeProbe(rows).supply.native_supply[0].cooldown_audit, {
    pool_calls: 11, cooling_slots: 11, selected_while_cooling: 1, connection_observed: 1,
    http_observed: 2, zero_http_attempts: 1, http_unconfirmed: 8,
    zero_connections: 3, absent_from_complete_summary: 1, unconfirmed: 6,
  });
});

test('search evidence retains publication date coverage diagnostics', () => {
  const record = buildSearchEvidenceRecord({ params: { query: 'fixture' }, response: {
    query: 'fixture', results: [], publication_date_coverage: {
      total: 3, published_at: 1, published_on: 2, any_date: 2,
    },
  }});
  assert.deepEqual(record.publication_date_coverage,
    { total: 3, published_at: 1, published_on: 2, any_date: 2 });
});

test('native supply distinguishes empty, failed, unobserved and filtered recall behind API fallback', () => {
  const report = { probe: 'wag-search-quality-probe', gateway_host: 'fixture', searches: [] };
  const api = { provider: 'baidu', engine: 'not-native' };
  function add(status, outcome, attempts, results = [api], config_digest = 'config') {
    const engines = [{ status: 'admitted', outcome, connection_attempts: attempts, result_count: outcome === 'ok' ? 1 : 0 }];
    report.searches.push({ trace_id: String(report.searches.length), params: { query: 'private' },
      query_echo_ok: true, results, elapsed_ms: 100, outbound_protection: { status, engines, config_digest } });
  }
  add('complete', 'empty', 1);
  add('partial', 'timeout', 1);
  add('partial', 'not_sent', 0);
  add('partial', 'timeout', null);
  add('complete', 'ok', 1, []);
  add('refused', null, null, [{ engine: 'x' }, { engine: 'y' }]);
  add('unfinished', null, null);
  add('complete', 'ok', 1, [{ engine: 'x' }, { engine: 'y' }]);
  add('complete', 'empty', 1, [], 'other');
  const summary = mergeSupplyReports([report]);
  assert.equal(summary.queries[0].failures, 2);
  assert.equal(summary.native_supply.length, 2);
  const [group, other] = summary.native_supply;
  assert.deepEqual(group.native_outcomes, { empty: 1, failed: 1, not_sent: 1, unknown: 1,
    not_returned: 1, refused: 1, unfinished: 1, returned: 1 });
  assert.equal(group.multi_engine_rate, 1 / 8);
  assert.equal(group.without_native_rate, 7 / 8);
  assert.equal(group.results, 6);
  assert.equal(other.publisher_instant_rate, null);
  assert.ok(!JSON.stringify(summary).includes('private'));
});

function protectedSupply(engines = ['a', 'b']) {
  return { version: 2, contract: 'wag.outbound.v2', enabled: true, status: 'complete', retryable: true,
    config_digest: 'a'.repeat(64), artifact_digest: 'b'.repeat(64), registry_digest: 'c'.repeat(64),
    engines: engines.map(engine => ({ engine, category: 'general', status: 'admitted', reason: null, outcome: 'ok',
      connection_attempts: 1, http_attempts: 1, reservations: 1, elapsed_s: .5, result_count: 1, deadline_exceeded: false })) };
}

test('an unselected admitted engine stops the batch and cannot satisfy SPEC74 on replay', async () => {
  const params = { query: 'fixture', language: 'zh-CN' };
  const value = { query: params.query, results: [{ engine: 'a' }, { engine: 'b' }],
    engine_pool: { source: 'config', layer: 'general', engines: ['a'] }, outbound_protection: protectedSupply() };
  const batch = await runSearchBatch([params, params], async () => ({
    content: [{ type: 'text', text: JSON.stringify(value) }],
  }));
  assert.equal(batch.stopped, true);
  assert.equal(batch.untested, 1);
  assert.equal(batch.searches[0].error_kind, 'engine_pool_mismatch');
  assert.equal(batch.searches[0].results.length, 2);
  const historical = { ...batch.searches[0], error_kind: null };
  const rows = Array.from({ length: 20 }, () => ({ ...historical }));
  const score = () => summarizeProbe(rows).supply.native_supply[0].spec74_comparison;
  assert.equal(score().remaining_calls, 0);
  assert.equal(score().confirmed_native_calls, 0);
  assert.equal(score().multi_engine_at_target, false);
  historical.engine_pool.engines.push('b');
  assert.equal(score().multi_engine_at_target, true);
  historical.engine_pool.cooling = ['b'];
  assert.equal(score().multi_engine_calls, 0);
  historical.engine_pool.engines = ['a'];
  Object.assign(historical.outbound_protection.engines[1], { status: 'skipped', outcome: null,
    result_count: 0, http_attempts: 0, connection_attempts: 0, reservations: 0, elapsed_s: null });
  assert.equal(score().confirmed_native_calls, 20);
  assert.equal(score().multi_engine_calls, 0);
});

test('invalid complete protection stops sampling and cannot contribute a successful call', async () => {
  const params = { query: 'sample' };
  const protection = protectedSupply();
  protection.engines[0].outcome = 'captcha';
  const batch = await runSearchBatch([params, params], async () => ({
    content: [{ type: 'text', text: JSON.stringify({ ...params, results: [], outbound_protection: protection }) }],
  }));
  assert.equal(batch.stopped, true);
  assert.equal(batch.untested, 1);
  assert.equal(batch.searches[0].error_kind, 'invalid_response');
  assert.equal(batch.searches[0].outbound_protection, null);
  assert.ok(Date.parse(batch.searches[0].finished_at) >= Date.parse(batch.searches[0].started_at));
  assert.equal(summarizeProbe(batch.searches).supply.native_supply[0].successful, 0);
});

test('serial sampling checks nested overlaps across reports, failures and distinct queries', () => {
  const report = (...searches) => ({ probe: 'wag-search-quality-probe', gateway_host: 'fixture', searches });
  const row = (id, start, end) => ({ trace_id: id, params: { query: id },
    started_at: new Date(start).toISOString(), finished_at: new Date(end).toISOString(), elapsed_ms: end - start });
  const first = row('a', 0, 100);
  const next = row('b', 100, 200);
  const check = (...reports) => mergeSupplyReports(reports).serial_sampling;
  assert.deepEqual(check(report(next), report(first)),
    { calls: 2, unknown_intervals: 0, overlapping_starts: 0, serial: true });
  const failed = { ...row('c', 10, 20), error_kind: 'transport_error' };
  const old = { trace_id: 'old', started_at: first.started_at, elapsed_ms: 10 };
  assert.deepEqual(check(report(first), report(failed, row('d', 30, 40), old)),
    { calls: 4, unknown_intervals: 1, overlapping_starts: 2, serial: false });
  for (const bad of [old, row('e', 100, 100), row('f', 100, 50), { ...next, elapsed_ms: 150 }]) {
    assert.equal(check(report(first, bad)).serial, null);
  }
  assert.equal(check(report()).serial, null);
});

test('offline supply CLI validates saved JSON before comparing native deliveries', t => {
  const dir = fs.mkdtempSync(path.join(tmpdir(), 'wag-supply-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'report.json');
  const row = { params: { query: 'private', language: 'en' }, results: [{ engine: 'a' }],
    query_echo_ok: true, outbound_protection: protectedSupply() };
  const report = JSON.stringify({ gateway_host: 'fixture', probe: 'wag-search-quality-probe', searches: [row] });
  const run = bytes => {
    fs.writeFileSync(file, bytes);
    return spawnSync(process.execPath, [path.join(moduleDir, 'search-quality-probe.mjs'), '--supply', file],
      { encoding: 'utf8', timeout: 30000, env: { ...process.env, GATEWAY_TOKEN: '' } });
  };
  const ok = run(report);
  assert.equal(ok.status, 0, ok.stderr);
  assert.equal(JSON.parse(ok.stdout).native_supply[0].spec74_comparison.confirmed_native_calls, 1);
  const ambiguous = run(report.replace('"status":"complete"', '"status":"partial","st\\u0061tus":"complete"'));
  assert.notEqual(ambiguous.status, 0);
  assert.match(ambiguous.stderr, /Duplicate JSON key/);
  assert.equal(ambiguous.stdout, '');
});

test('partial deliveries retain results and distinguish search timestamps from page evidence', () => {
  const time = { kind: 'published_at', value: '2026-12-31T10:08:19.000Z' };
  const metadata = { ...time, source: 'searxng.result.publishedDate' };
  const report = summarizeProbe([{ params: { query: 'private' }, query_echo_ok: true,
    outbound_protection: { status: 'partial', engines: [] }, results: [
      { temporal_evidence: [metadata, metadata] },
      { temporal_evidence: [{ ...time, source: 'html.meta' }] },
      { temporal_evidence: [{ ...metadata, value: '2026-12-31' }] },
    ] }]);
  const [window] = report.supply.native_supply;
  assert.equal(window.partial_calls, 1);
  assert.equal(window.results, 3);
  assert.equal(window.search_metadata_instants, 1);
  assert.equal(window.publisher_instants, 1);
});

test('title overlap separates repeats within one engine from shared headlines per response', () => {
  const row = { params: { query: 'private' }, query_echo_ok: true, results: [
    { engine: 'a', title: ' Café   news ' }, { engine: 'a', title: 'Cafe\u0301 news' },
    { engine: 'b', title: 'Café news' }, { engine: 'c', title: 'Café news' },
    { engine: 'b', title: 'Other' }, { engine: 'a', title: 'Other', provider: 'baidu' },
    { title: 'Other' }, { engine: 'b', title: ' ' },
  ] };
  const [window] = summarizeProbe([row, row, { ...row, error_kind: 'timeout' }]).supply.native_supply;
  assert.deepEqual(window.title_overlap, {
    attributed_titles: 10, distinct_titles: 4, cross_engine_titles: 2, within_engine_repeats: 2,
  });
  assert.ok(!JSON.stringify(window).includes('Café'));
});

test('SPEC74 counts proven HTTP delivery on reused connections at the 80% boundary', () => {
  const rows = Array.from({ length: 20 }, (_, i) => ({
    params: { query: 'private', language: 'zh-CN' }, elapsed_ms: 100, query_echo_ok: true,
    results: i < 4 ? [{ engine: 'a' }] : [{ engine: 'a' }, { engine: 'b' }],
    outbound_protection: protectedSupply(),
  }));
  const producer = rows[19].outbound_protection.engines[1];
  producer.connection_attempts = 0;
  const score = () => summarizeProbe(rows).supply.native_supply[0].spec74_comparison;
  assert.equal(score().multi_engine_calls, 16);
  assert.equal(score().multi_engine_at_target, true);
  producer.http_attempts = 0;
  assert.equal(score().multi_engine_calls, 15);
  assert.equal(score().multi_engine_at_target, false);
});

test('SPEC74 comparisons require complete native delivery and matching producers without dropping observations', () => {
  const rows = Array.from({ length: 20 }, (_, i) => ({
    params: { query: 'private', language: 'zh-CN' }, elapsed_ms: 100,
    results: i < 4 ? [{ engine: 'a' }] : [{ engine: 'a' }, { engine: 'b' }],
    query_echo_ok: true, outbound_protection: protectedSupply(),
  }));
  const summarize = () => summarizeProbe(rows).supply.native_supply[0];
  const original = rows[19];
  const partial = protectedSupply(['a', 'b', 'c']);
  Object.assign(partial, { status: 'partial', retryable: false });
  Object.assign(partial.engines[2], { outcome: 'timeout', result_count: 0 });
  for (const patch of [{ degraded: true }, { retryable: false }, { outbound_protection: partial },
    { outbound_protection: { ...protectedSupply(), version: 1 } }]) {
    rows[19] = { ...original, ...patch };
    const group = summarize();
    assert.equal(group.native_outcomes.returned, 20);
    assert.equal(group.multi_engine_rate, .8);
    assert.equal(group.spec74_comparison.without_native_below_target, false);
    assert.equal(group.spec74_comparison.multi_engine_at_target, false);
    assert.equal(group.spec74_comparison.latency_at_target, true);
  }
  for (const patch of [{ outcome: 'empty', result_count: 0 }, { http_attempts: 0 }, { http_attempts: null },
    { reservations: 0 }, { http_attempts: 2 }, { deadline_exceeded: true },
    { engine: 'a' }, { result_count: null }]) {
    rows[19] = { ...original, outbound_protection: protectedSupply() };
    Object.assign(rows[19].outbound_protection.engines[1], patch);
    const comparison = summarize().spec74_comparison;
    assert.equal(comparison.without_native_below_target, true);
    assert.equal(comparison.multi_engine_at_target, false);
    assert.equal(comparison.multi_engine_calls, 15);
  }
});

test('SPEC74 comparisons respect strict boundaries, full latency denominator and configuration separation', () => {
  const rows = Array.from({ length: 20 }, (_, i) => ({
    trace_id: String(i), params: { query: 'private', language: 'zh-CN' }, elapsed_ms: i === 19 ? 8000 : 4000,
    results: i === 0 ? [] : i < 4 ? [{ engine: 'a' }] : [{ engine: 'a' }, { engine: 'b' }],
    query_echo_ok: true, outbound_protection: protectedSupply(),
  }));
  const compare = () => summarizeProbe(rows).supply.native_supply[0].spec74_comparison;
  assert.equal(compare().query_class, 'zh_general');
  assert.equal(compare().without_native_below_target, false);
  assert.equal(compare().multi_engine_at_target, true);
  assert.equal(compare().latency_at_target, true);
  for (const row of rows) row.params.language = 'en';
  assert.equal(compare().without_native_below_target, true);
  rows[18].elapsed_ms = 4001;
  assert.equal(compare().latency_at_target, false);
  delete rows[18].elapsed_ms;
  assert.equal(compare().latency_at_target, null);
  for (const row of rows) Object.assign(row.params, { language: 'zh-CN', categories: 'news', time_range: 'day' });
  assert.equal(compare().query_class, 'zh_news_day');
  assert.equal(compare().multi_engine_min_percent, 50);
  assert.equal(compare().multi_engine_at_target, false);
  for (const [i, row] of rows.entries()) Object.assign(row, { time_range: 'day', time_range_applied: i < 14 });
  assert.equal(compare().multi_engine_at_target, true);
  assert.equal(summarizeProbe(rows).supply.native_supply[0].native_outcomes.relaxed_window, 6);
  rows[19].outbound_protection.config_digest = 'b';
  assert.equal(compare().remaining_calls, 1);
  assert.equal(compare().multi_engine_at_target, null);
});

test('published_at coverage separates verified page instants from API claims and mismatched pages', () => {
  const published_at = '2026-12-20T01:02:03.000Z';
  const dates = { published_at, published_on: '2026-12-20', precision: 'instant' };
  const url = 'https://paper.example/news';
  const page = { ...dates, url, policy: 'spec82_page_only', state: 'verified', date_level: 'E1',
    spec82_evidence: { ...dates, status: 'verified', evidence_level: 'E1', source: 'html.meta[property="article:published_time"]',
      evidence_url: url, conflict_count: 0 } };
  const row = buildSearchEvidenceRecord({ params: { query: 'private' }, response: { query: 'private', results: [
    page, { ...page, url: url + '/other' }, { ...page, spec82_evidence: { ...page.spec82_evidence, conflict_count: 1 } },
    { ...page, spec82_evidence: { ...page.spec82_evidence, source: 'html.meta' } },
    { ...dates, temporal_evidence: [{ kind: 'published_at', source: 'provider.aliyun.claimed_date', value: published_at }] },
    { published_at: '2026-12-20', temporal_evidence: [{ kind: 'published_at', source: 'html.meta', value: '2026-12-20' }] },
  ] } });
  const report = summarizeProbe([row]);
  assert.equal(report.results_with_publisher_instant, 1);
  assert.equal(report.supply.native_supply[0].published_at_rate, 5 / 6);
  assert.equal(report.supply.native_supply[0].publisher_instant_rate, 1 / 6);
  for (const claim of [{ final_url: url + '/other' }, { source: null }, { news_evidence: null },
    { time_range_status: null }]) {
    const invalid = buildSearchEvidenceRecord({ params: { query: 'private' },
      response: { query: 'private', results: [{ ...page, ...claim }] } });
    assert.equal(summarizeProbe([invalid]).results_with_publisher_instant, 0);
  }
});

test('zero new connections alone cannot establish whether HTTP was attempted', () => {
  const rows = [1, null, undefined, 0].map(http_attempts => ({
    params: { query: 'fixture' }, query_echo_ok: true, results: [], started_at: '2026-12-30T09:01:00Z',
    outbound_protection: { status: 'complete', engines: [{ engine: 'a', category: 'news',
      status: 'admitted', outcome: 'empty', result_count: 0, connection_attempts: 0, http_attempts }] },
  }));
  const supply = summarizeProbe(rows).supply;
  const [bucket] = supply.hourly;
  assert.equal(bucket.attempted, 1);
  assert.equal(bucket.http_without_new_connection, 1);
  assert.equal(bucket.empty, 1);
  assert.equal(bucket.not_sent, 1);
  assert.equal(bucket.attempt_unknown, 2);
  assert.deepEqual(supply.native_supply[0].native_outcomes, { empty: 1, unknown: 2, not_sent: 1 });
});

test('hourly supply separates late and unconfirmed responses from on-time delivery', () => {
  const sample = (patch, version = 2) => {
    const protection = protectedSupply(['a']);
    protection.version = version;
    Object.assign(protection.engines[0], patch);
    return { params: { query: 'private' }, query_echo_ok: true, results: [],
      started_at: '2026-12-30T09:01:00Z', outbound_protection: protection };
  };
  const empty = { outcome: 'empty', result_count: 0 };
  const supply = summarizeProbe([
    sample({ connection_attempts: 0 }), sample(empty),
    sample({ deadline_exceeded: true }), sample({ ...empty, deadline_exceeded: true }),
    sample({ http_attempts: 0 }), sample({ ...empty, http_attempts: null }),
    sample({ http_attempts: undefined }), sample({ http_attempts: 2 }),
    sample({ outcome: 'empty' }), sample({ result_count: 0 }), sample({}, 3),
  ]).supply;
  const [hour] = supply.hourly;
  assert.equal(hour.attempted, 11);
  assert.equal(hour.success_rate, 1 / 11);
  assert.equal(hour.nonempty, 1);
  assert.equal(hour.empty, 1);
  assert.equal(hour.late, 2);
  assert.equal(hour.unconfirmed, 7);
  assert.deepEqual(supply.native_supply[0].native_outcomes, { not_returned: 1, empty: 1, unknown: 9 });
});

test('a refused protocol retry after dispatch is a failed attempt, not an empty search', () => {
  const protection = protectedSupply(['a']);
  Object.assign(protection, { status: 'partial', retryable: false });
  protection.engines[0].outcome = 'protocol_retry_refused';
  protection.engines[0].result_count = null;
  const [group] = summarizeProbe([{ params: { query: 'fixture' }, results: [],
    outbound_protection: protection, error_kind: 'outbound_protection_refused' }]).supply.native_supply;
  assert.deepEqual(group.native_outcomes, { failed: 1 });
});

test('hourly timeouts distinguish HTTP attempts from connection activity and missing evidence', () => {
  const sample = (overrides, engine = 'sina') => ({
    started_at: '2026-12-31T22:27:25.969Z', params: { query: 'private' },
    outbound_protection: { status: 'partial', engines: [
      { engine, category: 'news', status: 'admitted', outcome: 'timeout', connection_attempts: 1, ...overrides },
    ] },
  });
  const { hourly } = summarizeProbe([
    sample({ http_attempts: 0 }), sample({ http_attempts: 1, connection_attempts: 0 }),
    sample({}), sample({ http_attempts: null }), sample({ http_attempts: -1 }),
    sample({ http_attempts: '0' }), sample({ http_attempts: false }),
    sample({ status: 'unfinished', http_attempts: 0 }), sample({ status: 'refused', http_attempts: 0 }),
    sample({ outcome: 'ok', result_count: 10, http_attempts: 1 }, 'chinaso news'),
  ]).supply;
  const sina = hourly.find(row => row.engine === 'sina');
  assert.deepEqual(sina.timeouts, { before_http: 1, http_attempted: 1, unknown: 5 });
  assert.equal(sina.attempted, 7);
  assert.equal(sina.http_without_new_connection, 1);
  assert.deepEqual(hourly.find(row => row.engine === 'chinaso news').timeouts,
    { before_http: 0, http_attempted: 0, unknown: 0 });
});

test('hourly native refusals separate throttling from cooldown without counting outbound attempts', () => {
  const searches = ['engine_rate', 'cooldown', 'engine_rate', 'private detail', undefined, '__proto__',
    'operator_hold', 'domestic_rate'].map((reason, index) => ({
    trace_id: String(index), params: { query: 'q' }, started_at: '2026-12-30T09:01:00Z',
    outbound_protection: { engines: [{ engine: index === 7 ? 'b' : 'a', category: 'news',
      status: index === 6 ? 'unfinished' : 'refused', reason }] },
  }));
  const { hourly } = summarizeProbe(searches).supply;
  assert.equal(hourly[0].refused, 6);
  assert.equal(hourly[0].unfinished, 1);
  assert.deepEqual(hourly[0].refusal_reasons, { engine_rate: 2, cooldown: 1, unknown: 3 });
  assert.deepEqual(hourly[1].refusal_reasons, { domestic_rate: 1 });
  assert.equal(hourly[0].attempted, 0);
  assert.equal(hourly[0].success_rate, null);
});

test('offline supply keeps refused hours, separates configurations and rejects duplicate traces', () => {
  const report = { probe: 'wag-search-quality-probe', gateway_host: 'fixture' };
  function row(trace_id, hour, status, outcome, elapsed_s, config_digest = 'a') {
    return { trace_id, params: { query: 'q' }, started_at: '2026-12-20T' + hour + ':04:00Z',
      query_echo_ok: status === 'admitted', elapsed_ms: 900,
      results: [{ engine: 'bing' }, { engine: 'bing' }, { provider: 'gdelt', engine: 'other' }],
      outbound_protection: { config_digest, engines: [{ engine: 'bing', category: 'general',
        status, outcome, elapsed_s, connection_attempts: outcome === 'not_sent' ? 0 : 1,
        result_count: outcome === 'ok' ? 1 : 0 }] } };
  }
  const first = { ...report, searches: [row('1', '09', 'admitted', 'ok', .1),
    row('2', '09', 'admitted', 'captcha', .5), row('3', '09', 'skipped', null, null)] };
  first.searches[0].results.push({ engine: 'yahoo' });
  const second = { ...report, searches: [row('4', '10', 'refused', null, null),
    row('5', '10', 'admitted', 'not_sent', 1, 'b')] };
  const { queries, hourly } = mergeSupplyReports([second, first]);
  assert.equal(queries[0].multi_engine_rate, .2);
  assert.equal(queries[0].failures, 2);
  assert.equal(hourly.length, 3);
  assert.equal(hourly[0].skipped, 1);
  assert.equal(hourly[0].success_rate, .5);
  assert.equal(hourly[0].captcha_rate, .5);
  assert.equal(hourly[0].p95_ms, 500);
  assert.equal(hourly[0].p50_ms, 100);
  assert.equal(hourly[1].refused, 1);
  assert.equal(hourly[1].success_rate, null);
  assert.equal(hourly[2].not_sent, 1);
  assert.equal(hourly[2].p95_ms, null);
  const unknown = row('6', '11', 'admitted', 'timeout', 1);
  unknown.outbound_protection.engines[0].connection_attempts = null;
  const missing = mergeSupplyReports([{ ...report, searches: [unknown] }]).hourly[0];
  assert.equal(missing.attempt_unknown, 1);
  assert.equal(missing.success_rate, null);
  assert.throws(() => mergeSupplyReports([first, first]), /Duplicate/);
  assert.throws(() => mergeSupplyReports([first, { ...second, gateway_host: 'other' }]), /Incompatible/);
});
