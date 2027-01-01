import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { localDayRequest, createLocalIndex } from './local-index.mjs';
import { searchQualityChecks } from './eval-case.mjs';
import crypto from 'node:crypto';
import http from 'node:http';
import path from 'node:path';
import { mkdtemp, rename, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { searchSearxng } from './search.mjs';
import { evaluateCase } from './eval-case.mjs';

// MCP-boundary regression for the opt-in news mode wiring added to server.mjs (SPEC #72 follow-up).
// The search module already tests ranking/dedup in isolation; this file checks that the *tool*
// forwards the caller's news control into `searchSearxng` and forwards the search-result-layer
// fields (`news_mode`/`news_ranking`/`dedup`) back to the MCP caller — and that a normal search
// stays byte-compatible (no new keys). Signals are explainable heuristics, never a claim of truth.

const moduleDir = path.dirname(fileURLToPath(import.meta.url));

// Fixed SearXNG-shaped response. Two distinct URLs survive normalization; the article URL arrives
// twice (once with a tracking param) so the multi-source dedup evidence is exercised.
const SEARCH_BODY = {
  results: [
    { title: 'Site home', url: 'https://home.example/', content: 'Welcome to our website.', engine: 'yandex', category: 'news' },
    { title: 'Detailed report on the event', url: 'https://publisher.example/2026/10/09/report', content: 'The full story of the event.', engine: 'quark', category: 'news' },
    { title: 'Duplicate copy of the report', url: 'https://publisher.example/2026/10/09/report?utm_source=news', content: 'The full story of the event.', engine: 'yandex', category: 'news' },
  ],
  number_of_results: 3,
  publication_date_coverage: { total: 3, published_at: 0, published_on: 0, any_date: 0,
    search_engine_claims: 0, page_verified: 0 },
};

async function listen(server) {
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return server.address().port;
}

async function searchFixture(t, getBody = () => SEARCH_BODY, environment = {}) {
  let calls = 0;
  const upstream = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://searxng.test');
    if (url.pathname !== '/search') { res.writeHead(404).end('unexpected fixture path'); return; }
    res.setHeader('content-type', 'application/json');
    const fixture = getBody(++calls, url.searchParams);
    res.statusCode = fixture.status ?? 200;
    res.end(JSON.stringify(fixture.body ?? fixture));
  });
  const upstreamPort = await listen(upstream);
  t.after(() => new Promise(resolve => { upstream.closeAllConnections(); upstream.close(resolve); }));

  const reservation = http.createServer();
  const gatewayPort = await listen(reservation);
  await new Promise(resolve => reservation.close(resolve));

  const token = crypto.randomUUID();
  const child = spawn(process.execPath, [path.join(moduleDir, 'server.mjs')], {
    cwd: moduleDir,
    env: {
      ...process.env,
      GATEWAY_TOKEN: token,
      CRAWL4AI_TOKEN: '',
      GATEWAY_BIND_HOST: '127.0.0.1',
      GATEWAY_HOST: '127.0.0.1',
      GATEWAY_ALLOWED_HOSTS: '127.0.0.1',
      GATEWAY_PORT: String(gatewayPort),
      GATEWAY_TOKEN_RATE_LIMIT: '1000',
      SEARXNG_URL: `http://127.0.0.1:${upstreamPort}`,
      ...environment,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  t.after(async () => {
    if (child.exitCode !== null || child.signalCode !== null) return;
    await new Promise(resolve => { child.once('exit', resolve); child.kill(); });
  });
  await new Promise((resolve, reject) => {
    let output = '';
    const timer = setTimeout(() => reject(new Error(`gateway startup timed out: ${output}`)), 20000);
    const finish = error => { clearTimeout(timer); error ? reject(error) : resolve(); };
    child.stdout.on('data', chunk => {
      output += chunk.toString();
      if (output.includes('web-access-gateway listening')) finish();
    });
    child.stderr.on('data', chunk => { output += chunk.toString(); });
    child.once('exit', code => finish(new Error(`gateway exited during startup (${code}): ${output}`)));
  });

  const connect = async headers => {
    const client = new Client({ name: 'search-news-contract-test', version: '1.0.0' });
    t.after(() => client.close());
    await client.connect(new StreamableHTTPClientTransport(new URL(`http://127.0.0.1:${gatewayPort}/mcp`), {
      requestInit: { headers: { authorization: `Bearer ${token}`, ...headers } },
    }));
    return { client, search: args => client.callTool({ name: 'web_search', arguments: args }) };
  };
  const health = headers => fetch(`http://127.0.0.1:${gatewayPort}/healthz`, {
    headers: { authorization: `Bearer ${token}`, ...headers },
  });
  return { ...await connect(), connect, health, calls: () => calls };
}

test('tool discovery preserves structured refusals and validates successful search results', async t => {
  const fixture = await searchFixture(t, call => call === 1 ? SEARCH_BODY : {
    results: [SEARCH_BODY.results[0]], number_of_results: 1,
  }, {
    WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_IMAGES: 'iconify',
    WAG_SEARCH_ENGINE_POOL_GENERAL: 'yandex',
  });
  const { tools } = await fixture.client.listTools();
  const toolNames = tools.map(tool => tool.name).sort();
  assert.deepEqual(toolNames, ['web_read', 'web_search'], 'the gateway exposes only the retained read and search tools');
  assert.equal(tools.some(tool => tool.name === 'web_browser'), false, 'web_browser must remain removed from MCP discovery');
  const schema = tools.find(tool => tool.name === 'web_search').outputSchema;
  assert.ok(schema.oneOf[0].required.includes('results'));
  assert.equal(schema.properties.query_hint.type, 'string');
  assert.match(tools.find(tool => tool.name === 'web_search').description, /concise topic keywords/);
  const refused = await fixture.search({ query: 'home', categories: 'images', engines: 'artic' });
  assert.equal(refused.isError, true);
  assert.equal(refused.structuredContent.error.kind, 'search_engine_not_allowed');
  const read = await fixture.client.callTool({ name: 'web_read', arguments: { url: 'http://127.0.0.1/' } });
  assert.equal(read.isError, true);
  assert.equal(read.structuredContent.error.kind, 'ssrf_blocked');
  assert.equal(fixture.calls(), 0);
  const mixed = await fixture.search({ query: 'home' });
  assert.equal(mixed.isError, true);
  assert.equal(mixed.structuredContent.error.kind, 'outbound_protection_refused');
  assert.equal(fixture.calls(), 1);
  const success = await fixture.search({ query: 'home' });
  assert.ok(success.structuredContent.results.length);
});

test('health confirms the running manifest binding without exposing it or searching', async t => {
  const manifest = '/opt/fixture/manifest.json';
  const pin = 'e'.repeat(64);
  const fixture = await searchFixture(t, () => SEARCH_BODY, {
    WAG_PROTECTION_MANIFEST: manifest, WAG_PROTECTION_MANIFEST_SHA256: pin,
  });
  for (const nonce of [undefined, 'invalid', '1'.repeat(32), '2'.repeat(32)]) {
    const response = await fixture.health(nonce ? { 'X-WAG-Manifest-Nonce': nonce } : {});
    assert.equal(response.status, 200);
    const expected = nonce?.length === 32
      ? crypto.createHash('sha256').update([nonce, manifest, pin].join('\0')).digest('hex') : null;
    assert.equal(response.headers.get('X-WAG-Manifest-Proof'), expected);
    const body = await response.text();
    assert.ok(!body.includes(manifest) && !body.includes(pin));
  }
  assert.equal(fixture.calls(), 0);
});

const strictDay = { query: '经济政策', time_range: 'day', time_window_strict: true };

test('local routing requires unpinned strict day and a compatible configuration', () => {
  assert.ok(localDayRequest(strictDay));
  assert.ok(localDayRequest({ ...strictDay, wechat_intent: true }), 'intent cannot bypass local-only routing');
  for (const override of [{ time_range: 'month' }, { time_window_strict: false }, { engines: 'bing' },
    { news_source: 'searxng' }, { news_source: 'gdelt' }, { news_mode: 'ranked' }, { page: 1 },
    { news_mode: 'verified', news_render: 'auto' },
    { language: 'zh' }, { categories: 'news' }, { query: 'site:example.org 经济' }]) {
    assert.equal(localDayRequest({ ...strictDay, ...override }), false);
  }
  assert.throws(() => createLocalIndex('spec78_legacy', tmpdir()));
  assert.throws(() => createLocalIndex('spec82_page_only', 'relative'));
  assert.throws(() => createLocalIndex('spec82_page_only', tmpdir(), { WAG_SEARCH_LOCAL_OPENCC: 'yes' }));
  assert.throws(() => createLocalIndex('spec82_page_only', tmpdir(), { WAG_SEARCH_LOCAL_EXPANSION_SHA256: 'bad' }));
});

async function buildLocalIndex(directory) {
  const retrieved_at = new Date(Date.now() - 60000).toISOString();
  const published = new Date(Date.now() - 3600000).toISOString();
  const html = '<meta name="pubdate" content="' + published + '">';
  const manifest = path.join(directory, 'manifest.json');
  const database = path.join(directory, 'index.sqlite');
  await writeFile(path.join(directory, 'publishers.json'), JSON.stringify({
    dispatch: { publisher: 'city', tier: 'T1' }, council: { publisher: 'council', tier: 'T5' },
  }));
  await writeFile(path.join(directory, 'article.html'), html);
  const article = {
    snapshot: 'article.html', sha256: crypto.createHash('sha256').update(html).digest('hex'),
    document_id: 'article', canonical_url: 'https://city.example/report', title: '经济政策',
    body: '经济政策最新报道 Transit update', source_id: 'dispatch', source_tier: 'T1', retrieved_at,
  };
  const old = html.replace(published, new Date(Date.now() - 48 * 3600000).toISOString());
  await writeFile(path.join(directory, 'old.html'), old);
  const original = html.replace(published, new Date(Date.now() - 7200000).toISOString());
  await writeFile(path.join(directory, 'original.html'), original);
  const report = { ...article, title: 'Wetlands restoration report',
    body: 'The wetlands restoration project will reopen the riverside trail this weekend.' };
  await writeFile(manifest, JSON.stringify({ version: 1, documents: [
    { ...report, document_id: 'copy', canonical_url: 'https://city.example/copy' },
    { ...report, document_id: 'original', canonical_url: 'https://council.example/original',
      source_id: 'council', source_tier: 'T5', snapshot: 'original.html', sha256: crypto.createHash('sha256').update(original).digest('hex') },
    { ...article, page_url: article.canonical_url + '?utm_source=archive' },
    { ...article, document_id: 'council', canonical_url: 'https://city.example/council',
      source_id: 'council', source_tier: 'T5', title: 'Transit update', body: 'New bus lines' },
    { ...article, document_id: 'old', canonical_url: 'https://city.example/old', snapshot: 'old.html',
      sha256: crypto.createHash('sha256').update(old).digest('hex'), title: 'Transit update', body: 'Old timetable',
    },
  ] }));
  execFileSync('python3', ['-B', path.resolve(moduleDir, '../scripts/spec82-index-ingest.py'),
    '--manifest', manifest, '--database', database]);
  return { database, published, retrieved_at };
}

test('local strict day requires no outbound services and respects cancellation', async () => {
  let calls = 0;
  const external = () => { calls++; throw new Error('unexpected external call'); };
  const result = await searchSearxng({
    input: strictDay, evidencePolicy: 'spec82_page_only', localIndex: async () => 'local',
    protectionState: { snapshot: external }, providerRouting: { active: true, search: external },
    discoverGdelt: external, verifyPage: external, fetchImpl: external,
  });
  assert.equal(result, 'local');
  assert.equal(calls, 0);
  const localIndex = createLocalIndex('spec82_page_only', tmpdir());
  await assert.rejects(localIndex({ input: strictDay, now: Date.now, signal: AbortSignal.abort() }),
    { kind: 'local_index_unavailable' });
});

test('gateway refuses an unusable local index before listening', async t => {
  const directory = await mkdtemp(path.join(tmpdir(), 'wag-index-startup-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const { database } = await buildLocalIndex(directory);
  const start = () => searchFixture(t, () => ({ results: [] }), {
    WAG_SEARCH_LOCAL_INDEX_DIR: directory, WAG_SEARCH_EVIDENCE_POLICY: 'spec82_page_only',
  });
  await writeFile(path.join(directory, 'publishers.json'), '{"dispatch":{"publisher":"city","tier":"T1"}}');
  await assert.rejects(start(), /Local search index unavailable/);
  await writeFile(database, 'corrupt');
  await assert.rejects(start(), /Local search index unavailable/);
});

test('local OpenCC requires the service interpreter and converts traditional MCP queries when installed', async t => {
  const directory = await mkdtemp(path.join(tmpdir(), 'wag-local-opencc-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  await buildLocalIndex(directory);
  const start = () => searchFixture(t, () => ({ results: [] }), {
    WAG_SEARCH_LOCAL_INDEX_DIR: directory, WAG_SEARCH_EVIDENCE_POLICY: 'spec82_page_only',
    WAG_SEARCH_LOCAL_OPENCC: '1',
  });
  const installed = execFileSync('python3', ['-E', '-s', '-B', '-c',
    'import importlib.util; print(int(importlib.util.find_spec("opencc") is not None))'], { encoding: 'utf8' });
  if (installed.trim() === '0') {
    await assert.rejects(start(), /Local search index unavailable/);
    return;
  }
  const fixture = await start();
  const reply = await fixture.search({ ...strictDay, query: '經濟', news_mode: 'verified' });
  assert.equal(reply.structuredContent.results[0].url, 'https://city.example/report');
  assert.equal(fixture.calls(), 0);
});

test('strict MCP searches use pinned local aliases and translations and reject drift without egress', async t => {
  const directory = await mkdtemp(path.join(tmpdir(), 'wag-local-expansion-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  await buildLocalIndex(directory);
  const file = path.join(directory, 'expansion.json');
  const vocabulary = JSON.stringify({ aliases: [['经策', '经济政策']], technology: { 公交快讯: 'Transit update' } });
  const env = { WAG_SEARCH_LOCAL_INDEX_DIR: directory, WAG_SEARCH_EVIDENCE_POLICY: 'spec82_page_only',
    WAG_SEARCH_LOCAL_EXPANSION_SHA256: crypto.createHash('sha256').update(vocabulary).digest('hex') };
  await writeFile(file, vocabulary);
  const fixture = await searchFixture(t, () => ({ results: [] }), env);
  for (const [query, expected] of [['经策', 'report'], ['公交快讯', 'council']]) {
    const reply = await fixture.search({ ...strictDay, query, news_mode: 'verified' });
    const rows = reply.structuredContent.results;
    assert.ok(rows.some(row => row.url === 'https://city.example/' + expected), JSON.stringify(reply));
    assert.ok(rows.every(row => row.state === 'verified' && !row.url.endsWith('/old')));
  }
  const long = await fixture.search({ ...strictDay, query: 'x'.repeat(300) });
  assert.deepEqual(long.structuredContent.results, []);
  await writeFile(file, '{}');
  const failure = await fixture.search({ ...strictDay, query: '经策' });
  assert.equal(failure.structuredContent.error.kind, 'local_index_unavailable');
  assert.equal(fixture.calls(), 0);
  await assert.rejects(searchFixture(t, () => ({ results: [] }), env), /Local search index unavailable/);
});

test('strict local MCP search preserves archive evidence and never falls through on empty or failure', async t => {
  const directory = await mkdtemp(path.join(tmpdir(), 'wag-local-day-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const { database, published, retrieved_at } = await buildLocalIndex(directory);
  const fixture = await searchFixture(t, () => ({ results: [] }), {
    WAG_SEARCH_LOCAL_INDEX_DIR: directory, WAG_SEARCH_EVIDENCE_POLICY: 'spec82_page_only',
  });
  const unavailable = async () => {
    const result = await fixture.search(strictDay);
    assert.equal(result.structuredContent.error.kind, 'local_index_unavailable');
    assert.ok(!JSON.stringify(result).includes(path.basename(directory)));
    assert.equal(fixture.calls(), 0);
  };
  await rename(database, database + '.offline');
  await unavailable();
  await rename(database + '.offline', database);
  const hit = await fixture.search({ ...strictDay, news_mode: 'verified', news_min_sources: 2, news_max_reads: 0 });
  assert.notEqual(hit.isError, true, JSON.stringify(hit));
  const { results, news_verification: counts } = hit.structuredContent;
  assert.equal(results.length, 1);
  assert.equal(results[0].source.host, 'city.example');
  assert.ok(searchQualityChecks(hit.structuredContent, 'city.example').every(check => check.passed));
  assert.match(results[0].news_evidence.evidence_url, /utm_source=archive/);
  assert.equal(results[0].retrieved_at, retrieved_at);
  assert.equal(results[0].published_at, published);
  assert.equal(results[0].spec82_evidence.publisher, 'city');
  assert.equal(results[0].spec82_evidence.source_tier, 'T1');
  assert.equal(results[0].cluster_representative, false);
  assert.equal(counts.source, 'local_index');
  assert.equal(counts.status, 'partial');
  assert.equal(counts.read_attempts, 0);
  assert.equal(counts.distinct_publishers, 1);
  const transit = await fixture.search({ ...strictDay, query: 'Transit update', news_mode: 'verified' });
  const summary = transit.structuredContent.news_verification;
  assert.equal(summary.candidate_count, 3);
  assert.equal(summary.stale_count, 1);
  assert.equal(summary.distinct_publishers, 2);
  assert.equal(summary.status, 'verified');
  const cluster = await fixture.search({ ...strictDay, query: 'Wetlands', news_mode: 'verified' });
  const representatives = cluster.structuredContent.results;
  assert.equal(representatives.length, 1);
  assert.equal(representatives[0].url, 'https://council.example/original');
  assert.equal(representatives[0].spec82_evidence.reprint_count, 1);
  assert.equal(representatives[0].spec82_evidence.publisher, 'council');
  assert.equal(representatives[0].spec82_evidence.source_tier, 'T5');
  assert.equal(representatives[0].cluster_representative, true);
  assert.equal(cluster.structuredContent.news_verification.distinct_publishers, 1);
  const empty = await fixture.search({ ...strictDay, query: 'notpresentword' });
  assert.deepEqual(empty.structuredContent.results, []);
  assert.deepEqual(empty.structuredContent.provider_attempts, []);
  await writeFile(database, 'corrupt');
  await unavailable();
  await fixture.search({ ...strictDay, engines: 'bing' });
  assert.equal(fixture.calls(), 1);
});

function engine(status, changes = {}) {
  return { engine: 'bing', category: 'general', status, reason: null, outcome: null, reservations: 0,
    connection_attempts: null, http_attempts: null, result_count: null, elapsed_s: null,
    deadline_exceeded: false, ...changes };
}

function summary(status, engines) {
  return { version: 2, contract: 'wag.outbound.v2', enabled: true, artifact_digest: 'b'.repeat(64),
    registry_digest: 'a'.repeat(64), config_digest: 'c'.repeat(64), status, retryable: status === 'complete', engines };
}

test('a release header cannot fall through to an ordinary search without a manifest', async t => {
  const fixture = await searchFixture(t, () => SEARCH_BODY, { WAG_PROTECTION_MANIFEST: '', ARTIFACT_MANIFEST_PATH: '' });
  for (const [header, reason] of [['x'.repeat(32), 'invalid_release_id'], ['d'.repeat(32), 'manifest_required']]) {
    const client = await fixture.connect({ 'X-WAG-Release-Attempt': header });
    const result = await client.search({ query: 'release search' });
    assert.equal(result.isError, true);
    assert.equal(result.structuredContent.blocked_reason, reason);
  }
  assert.equal(fixture.calls(), 0);
  const ordinary = await fixture.search({ query: 'ordinary search' });
  assert.notEqual(ordinary.isError, true);
  assert.equal(fixture.calls(), 1);
});

test('release mode rejects a redirect at the upstream search boundary', async () => {
  const descriptor = summary('complete', []);
  let sends = 0;
  await assert.rejects(searchSearxng({
    baseUrl: 'http://fixture.test', input: { query: 'release' }, releaseId: 'd'.repeat(32),
    protectionState: { snapshot: async () => ({ enabled: true, descriptor }), consumeReleaseIngress: async () => ({ success: true }) },
    fetchImpl: async (_url, options) => {
      sends++;
      assert.equal(options.redirect, 'error');
      throw new Error('redirect refused by fetch');
    },
  }), /redirect refused by fetch/);
  assert.equal(sends, 1);
});

for (const refused of [false, true]) {
test(`one receipt authorizes one backend transaction for ${refused ? 'a native refusal' : 'an empty result'}`, { skip: process.platform === 'win32' }, async t => {
  const directory = await mkdtemp(path.join(tmpdir(), 'wag-ingress-test-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const id = 'd'.repeat(32);
  const complete = summary('complete', [engine('admitted', { outcome: 'empty' })]);
  const { enabled, status, retryable, engines, ...descriptor } = complete;
  const interpreter = path.join(directory, 'protection-fixture');
  // Exercise the real MCP ingress and adapter wire. A dedicated installed-A
  // acceptance exercises the ledger itself.
  await writeFile(interpreter, `#!/bin/sh
case "$5" in
  snapshot) printf '%s\\n' '${JSON.stringify({ enabled: true, descriptor })}';;
  consume-release-ingress)
    if [ "\${11}" != "${id}" ]; then printf '%s\\n' '{"error":true,"reason":"evidence_unknown"}'; exit 1; fi
    if (set -C; : > "${path.join(directory, 'consumed')}") 2>/dev/null; then
      printf '%s\\n' '{"success":true}'
    else
      printf '%s\\n' '{"error":true,"reason":"release_consumed"}'; exit 1
    fi;;
  *) exit 2;;
esac
`, { mode: 0o700 });
  await buildLocalIndex(directory);
  const native = refused ? summary('refused', [engine('refused', { reason: 'engine_rate' })]) : complete;
  const fixture = await searchFixture(t, () => ({ results: [], outbound_protection: native }),
    { WAG_PROTECTION_MANIFEST: path.join(directory, 'fixture.json'), WAG_PROTECTION_MANIFEST_SHA256: 'a'.repeat(64),
      SEARXNG_PYTHON: interpreter,
      WAG_SEARCH_EVIDENCE_POLICY: 'spec82_page_only', WAG_SEARCH_LOCAL_INDEX_DIR: directory });
  const headers = (attempt, digest = 'a'.repeat(64)) => ({
    'X-WAG-Release-Attempt': attempt,
    'X-WAG-Manifest-Proof': crypto.createHash('sha256')
      .update([attempt, path.join(directory, 'fixture.json'), digest].join('\0')).digest('hex'),
  });
  const orphan = await fixture.connect({ 'X-WAG-Manifest-Proof': headers(id)['X-WAG-Manifest-Proof'] });
  const incomplete = await orphan.search(strictDay);
  assert.equal(incomplete.isError, true);
  assert.equal(incomplete.structuredContent.blocked_reason, 'invalid_release_id');
  assert.equal(fixture.calls(), 0);
  for (const stale of [{ 'X-WAG-Release-Attempt': id }, headers(id, 'b'.repeat(64))]) {
    const mismatch = await fixture.connect(stale);
    const denied = await mismatch.search(strictDay);
    assert.equal(denied.structuredContent.blocked_reason, 'provenance_error');
    assert.equal(denied.structuredContent.backend_transactions, 0);
    assert.equal(denied.structuredContent.release_id, id);
    assert.equal(fixture.calls(), 0);
  }
  const invalid = await fixture.connect(headers('e'.repeat(32)));
  const missing = await invalid.search(strictDay);
  assert.equal(missing.structuredContent.blocked_reason, 'evidence_unknown');
  assert.equal(missing.structuredContent.release_id, 'e'.repeat(32));
  assert.equal(missing.structuredContent.backend_transactions, 0);
  assert.equal(fixture.calls(), 0);
  const client = await fixture.connect(headers(id));
  const result = await client.search(strictDay);
  if (refused) {
    assert.equal(result.isError, true);
    assert.deepEqual(result.structuredContent.outbound_protection, native);
  } else {
    assert.notEqual(result.isError, true);
    assert.equal(result.structuredContent.time_range_applied, true);
  }
  assert.equal(result.structuredContent.release_id, id);
  assert.equal(result.structuredContent.backend_transactions, 1);
  const replay = await client.search(strictDay);
  assert.equal(replay.structuredContent.blocked_reason, 'release_consumed');
  assert.equal(replay.structuredContent.release_id, id);
  assert.equal(replay.structuredContent.backend_transactions, 0);
  assert.equal(fixture.calls(), 1);
});
}

test('native refusals stop fallback, MCP search and evaluator retries at one transaction', async t => {
  const { enabled, status, retryable, engines, ...descriptor } = summary('complete', []);
  const cases = ['engine_rate', 'domestic_rate', 'cooldown', 'clock_error', 'storage_error', 'unfinished_attempt']
    .map(reason => {
      const state = reason === 'unfinished_attempt' ? 'unfinished' : 'refused';
      return [reason, summary(state, [engine(state, { reason })])];
    });
  cases.push(['provenance_error', { ...summary('complete', []), version: 1 }]);
  const env = { WAG_PROTECTION_MANIFEST: '', ARTIFACT_MANIFEST_PATH: '' };
  if (process.platform !== 'win32') {
    const directory = await mkdtemp(path.join(tmpdir(), 'wag-snapshot-test-'));
    t.after(() => rm(directory, { recursive: true, force: true }));
    const interpreter = path.join(directory, 'snapshot');
    await writeFile(interpreter, `#!/bin/sh
[ "$5" = snapshot ] || exit 2
printf '%s\\n' '${JSON.stringify({ enabled: true, descriptor })}'
`, { mode: 0o700 });
    Object.assign(env, { WAG_PROTECTION_MANIFEST: path.join(directory, 'fixture.json'),
      WAG_PROTECTION_MANIFEST_SHA256: 'a'.repeat(64), SEARXNG_PYTHON: interpreter });
    cases.push(['provenance_error', undefined]);
  }
  let response;
  const fixture = await searchFixture(t, () => response, env);
  for (const [reason, native] of cases) {
    response = { results: [], outbound_protection: native };
    const input = { query: 'report', time_range: 'day' };
    const before = fixture.calls();
    let attempts = 0;
    const evaluation = await evaluateCase({ tool: 'web_search', retry: true, retryQuality: true, run: async () => {
      attempts++;
      const result = await fixture.search(input);
      assert.equal(result.isError, true);
      assert.equal(result.structuredContent.blocked_reason, reason);
      assert.equal(result.structuredContent.retryable, false);
      return { payload: result.structuredContent };
    } });
    assert.equal(evaluation.error.kind, 'outbound_protection_refused', reason);
    assert.equal(attempts, 1);
    assert.equal(fixture.calls() - before, 1);

    let searches = 0, providers = 0, gdelt = 0;
    await assert.rejects(searchSearxng({
      baseUrl: 'http://searxng.test', evidencePolicy: 'spec82_page_only', timeWindowStrict: true,
      input: { ...input, time_window_strict: true, news_mode: 'verified', news_source: 'hybrid' },
      protectionState: { snapshot: async () => ({ enabled: true, descriptor }) },
      fetchImpl: async () => { searches++; return Response.json(response); },
      providerRouting: { active: true, search: async () => { providers++; } },
      discoverGdelt: async () => { gdelt++; },
    }), { kind: 'outbound_protection_refused', blockedReason: reason, retryable: false });
    assert.deepEqual({ searches, providers, gdelt }, { searches: 1, providers: 0, gdelt: 0 });
  }
});

test('MCP projects a native refusal on a non-2xx response without retrying or leaking raw text', async t => {
  const native = summary('refused', [engine('refused', { reason: 'engine_rate' })]);
  const fixture = await searchFixture(t, () => ({ status: 503, body: {
    results: [], outbound_protection: native, unresponsive_engines: [['bing', 'private-backend-note']],
  } }));
  const result = await fixture.search({ query: 'private-query-marker', time_range: 'day' });
  assert.equal(result.isError, true);
  assert.equal(result.structuredContent.error.kind, 'outbound_protection_refused');
  assert.equal(result.structuredContent.blocked_reason, 'engine_rate');
  assert.equal(result.structuredContent.retryable, false);
  assert.equal(Object.hasOwn(result.structuredContent, 'backend_transactions'), false);
  assert.deepEqual(result.structuredContent.outbound_protection, native);
  assert.doesNotMatch(JSON.stringify(result), /private-backend-note|private-query-marker/);
  assert.equal(fixture.calls(), 1);
});

test('MCP honors an enabled backend refusal when the gateway protection mode is off', async t => {
  const native = summary('refused', [engine('refused', { reason: 'storage_error' })]);
  const fixture = await searchFixture(t, () => ({ ...SEARCH_BODY, outbound_protection: native }));
  const result = await fixture.search({ query: 'ordinary search' });

  assert.equal(result.isError, true);
  assert.equal(result.structuredContent.error.kind, 'outbound_protection_refused');
  assert.equal(result.structuredContent.blocked_reason, 'storage_error');
  assert.equal(result.structuredContent.retryable, false);
  assert.deepEqual(result.structuredContent.outbound_protection, native);
  assert.equal(fixture.calls(), 1);
});

test('MCP keeps free search diagnostics without routing to paid providers', async t => {
  const native = summary('complete', [engine('admitted', { engine: 's1search', outcome: 'ok',
    reservations: 2, connection_attempts: 1, http_attempts: 2, result_count: 1, elapsed_s: 0.4 })]);
  const fixture = await searchFixture(t, () => ({ outbound_protection: native,
    results: [{ title: 'Report', url: 'https://example.org/report', engine: 's1search', category: 'general' }] }),
  { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_GENERAL: 's1search' });
  const result = await fixture.search({ query: 'report' });
  assert.notEqual(result.isError, true, JSON.stringify(result));
  const payload = result.structuredContent;
  const [row] = payload.results;
  assert.deepEqual([row.provider, row.date_level, row.state, row.cluster_representative],
    ['searxng', 'E5', 'unknown', false]);
  assert.equal(row.spec82_evidence.status, row.state);
  assert.equal(payload.provider_attempts, undefined);
  assert.deepEqual(payload.outbound_protection, native);
  assert.equal(fixture.calls(), 1);
});

test('MCP preserves partial native results and keeps protected supply marked degraded', async t => {
  const native = summary('partial', [engine('admitted', { outcome: 'ok', reservations: 1, result_count: 1 }),
    engine('refused', { engine: 'yandex', reason: 'clock_error' })]);
  const fixture = await searchFixture(t, () => ({ ...SEARCH_BODY, outbound_protection: native }));
  const result = await fixture.search({ query: 'report', time_range: 'day' });
  assert.notEqual(result.isError, true);
  const response = result.structuredContent;
  assert.equal(response.degraded, true);
  assert.equal(response.retryable, false);
  assert.equal(response.time_range_applied, true);
  assert.equal(response.results.length, 2);
  assert.deepEqual(response.outbound_protection, native);
  assert.equal(fixture.calls(), 1);
});

test('MCP refuses protected partial hits without strict publisher verification', async t => {
  const native = summary('partial', [engine('admitted', { outcome: 'ok', reservations: 1, result_count: 1 }),
    engine('refused', { engine: 'yandex', reason: 'clock_error' })]);
  const fixture = await searchFixture(t, () => ({ ...SEARCH_BODY, outbound_protection: native }),
    { WAG_SEARCH_EVIDENCE_POLICY: 'spec82_page_only' });
  const result = await fixture.search({ query: 'report', time_range: 'day', time_window_strict: true,
    news_mode: 'verified', news_source: 'feeds' });
  assert.equal(result.isError, true);
  assert.equal(result.structuredContent.error.kind, 'outbound_protection_refused');
  assert.equal(result.structuredContent.retryable, false);
  assert.deepEqual(result.structuredContent.outbound_protection, native);
  assert.equal(fixture.calls(), 1);
});

function assertNewsKeys(payload) {
  assert.equal(payload.news_mode, true, 'news_mode must be forwarded to the MCP caller');
  assert.equal(payload.news_ranking.applied, true);
  assert.equal(payload.news_ranking.total, 2);
  assert.ok(payload.news_ranking.moved >= 1, 'the article must be promoted above the navigational root');
  assert.equal(payload.dedup.raw_results, 3);
  assert.equal(payload.dedup.unique_urls, 2);
  assert.equal(payload.dedup.merged, 1);
  assert.equal(payload.dedup.multi_source, 1);
  const merged = payload.dedup.sources.find(item => item.url === 'https://publisher.example/2026/10/09/report');
  assert.deepEqual(merged.engines.sort(), ['quark', 'yandex']);
}

test('web_search auto-opts into news mode for a news category and forwards the news/dedup fields', { timeout: 30000 }, async t => {
  const { search } = await searchFixture(t);
  const result = await search({ query: 'report', categories: 'news' });
  assert.notEqual(result.isError, true, JSON.stringify(result));
  const payload = result.structuredContent;

  assertNewsKeys(payload);

  // Result set is unchanged in size (recall preserved) but reordered: the article outranks the root.
  assert.equal(payload.results.length, 2);
  assert.deepEqual(payload.publication_date_coverage,
    { total: 2, published_at: 0, published_on: 1, any_date: 1, search_engine_claims: 0, page_verified: 0 });
  assert.equal(payload.results[0].url, 'https://publisher.example/2026/10/09/report');
  assert.equal(payload.results.at(-1).url, 'https://home.example/');
  // category / engine / source survive on every result through the reordering.
  for (const item of payload.results) {
    assert.equal(item.category, 'news');
    assert.ok(item.engine);
    assert.equal(item.source.host, new URL(item.url).hostname);
  }
  // The text channel (not only structuredContent) carries the forwarded fields.
  const textPayload = JSON.parse(result.content[0].text);
  assert.equal(textPayload.news_mode, true);
  assert.equal(Object.hasOwn(textPayload, 'news_ranking'), true);
  assert.equal(Object.hasOwn(textPayload, 'dedup'), true);
});

test('web_search honours an explicit news_mode flag independent of the category', { timeout: 30000 }, async t => {
  const { search } = await searchFixture(t);

  const forced = await search({ query: 'report', news_mode: true });
  assert.notEqual(forced.isError, true, JSON.stringify(forced));
  assertNewsKeys(forced.structuredContent);

  const forcedOff = await search({ query: 'report', categories: 'news', news_mode: false });
  assert.notEqual(forcedOff.isError, true, JSON.stringify(forcedOff));
  assert.equal(Object.hasOwn(forcedOff.structuredContent, 'news_mode'), false);
  assert.equal(Object.hasOwn(forcedOff.structuredContent, 'news_ranking'), false);
  assert.equal(Object.hasOwn(forcedOff.structuredContent, 'dedup'), false);
  assert.equal(forcedOff.structuredContent.results[0].url, 'https://home.example/', 'novelty-off keeps engine order');
});

test('normal web_search stays compatible: no news keys and unchanged engine order', { timeout: 30000 }, async t => {
  const { search } = await searchFixture(t);
  const result = await search({ query: 'report' });
  assert.notEqual(result.isError, true, JSON.stringify(result));
  const payload = result.structuredContent;

  assert.equal(Object.hasOwn(payload, 'news_mode'), false);
  assert.equal(Object.hasOwn(payload, 'image_counts'), false);
  assert.equal(Object.hasOwn(payload, 'news_ranking'), false);
  assert.equal(Object.hasOwn(payload, 'dedup'), false);
  assert.equal(payload.results[0].url, 'https://home.example/', 'normal mode keeps engine order');
  // The pre-existing diagnostics shape is untouched.
  assert.equal(typeof payload.filtered_out, 'number');
  assert.deepEqual(payload.publication_date_coverage,
    { total: 2, published_at: 0, published_on: 1, any_date: 1, search_engine_claims: 0, page_verified: 0 });
  assert.equal(typeof payload.trace_id, 'string');
});

test('reviewed MCP pools exclude a suspended engine across processes without suppressing healthy sources', { timeout: 60000 }, async t => {
  const dir = await mkdtemp(path.join(tmpdir(), 'wag-reviewed-'));
  t.after(() => rm(dir, { recursive: true, force: true }));
  const env = { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_EXCLUSION_DIR: dir,
    WAG_SEARCH_ENGINE_POOL_IMAGES: 'artic,iconify', WAG_SEARCH_DEFAULT_IMAGES: 'iconify' };
  const calls = [];
  const first = await searchFixture(t, (_, params) => {
    calls.push(params.get('engines'));
    return { results: [], unresponsive_engines: [['artic', 'suspended: timeout']] };
  }, env);
  const input = { query: 'home', categories: 'images', engines: 'artic' };
  const noHits = await first.search(input);
  assert.equal(noHits.structuredContent.zero_result_reason, 'engine_failure_reported');
  const second = await searchFixture(t, (_, params) => {
    calls.push(params.get('engines'));
    return { results: [] };
  }, env);
  const refused = await second.search(input);
  assert.equal(refused.isError, true);
  assert.equal(JSON.parse(refused.content[0].text).error.kind, 'search_engine_pool_empty');
  await second.search({ query: 'home', categories: 'images' });
  assert.deepEqual(calls, ['artic', 'iconify']);
});

for (const name of ['Kozmonavt', 'YaCy']) {
  test(`${name} requires explicit configuration and selection and respects durable exclusions`, { timeout: 60000 }, async t => {
    const id = name.toLowerCase();
    const calls = [];
    const backend = (_, params) => {
      const engine = params.get('engines');
      calls.push(engine);
      return { results: [{ engine, title: 'Museum', url: 'https://example.org/' }] };
    };
    const env = { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_GENERAL: `s1search,${id}`, WAG_SEARCH_ENGINE_POOL_IMAGES: 'uxwing' };
    const ordinary = await searchFixture(t, backend, env);
    const named = { query: 'museum', engines: name };
    assert.equal((await ordinary.search(named)).structuredContent.error.kind, 'search_engine_not_allowed');
    const dir = await mkdtemp(path.join(tmpdir(), 'wag-named-'));
    t.after(() => rm(dir, { recursive: true, force: true }));
    const staged = await searchFixture(t, backend, { ...env, WAG_SEARCH_EXPLICIT_GENERAL: id,
      WAG_SEARCH_EXCLUSION_DIR: dir });
    assert.equal((await staged.search({ ...named, categories: 'images' })).structuredContent.error.kind,
      'search_engine_not_allowed');
    await staged.search({ query: named.query });
    assert.equal((await staged.search(named)).structuredContent.results[0].engine, id);
    await writeFile(path.join(dir, `${id}.disabled`), 'timeout\n');
    assert.equal((await staged.search(named)).structuredContent.error.kind, 'search_engine_pool_empty');
    assert.deepEqual(calls, ['s1search', id]);
  });
}

test('reviewed text rows require on-time producer counts before deduplication', async t => {
  const hit = { engine: 's1search', title: 'Museum', url: 'https://example.org/' };
  const ok = engine('admitted', { engine: hit.engine, outcome: 'ok', result_count: 1 });
  const spare = { ...ok, engine: 'yandex', result_count: 5 };
  let body;
  const fixture = await searchFixture(t, () => body, {
    WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_GENERAL: 's1search,yandex',
  });
  const request = { query: 'museum' };
  for (const [producer, results] of [[{ ...ok, deadline_exceeded: true }, [hit]],
    [{ ...ok, result_count: null }, [hit]], [{ ...ok, result_count: 0 }, [hit]],
    [{ ...ok, category: 'images' }, [hit]], [ok, [hit, hit]]]) {
    body = { results, outbound_protection: summary('complete', [producer, spare]) };
    const reply = await fixture.search(request);
    assert.equal(reply.isError, true);
    assert.equal(reply.structuredContent.blocked_reason, 'provenance_error');
    assert.equal(reply.structuredContent.retryable, false);
  }
  body = { results: [hit], outbound_protection: summary('complete', [ok, spare]) };
  assert.equal((await fixture.search(request)).structuredContent.results[0].engine, hit.engine);
  assert.equal(fixture.calls(), 6);
});

test('reviewed reference search keeps single-character definitions out of entity queries', { timeout: 60000 }, async t => {
  const calls = [];
  const backend = (_, params) => {
    const engine = params.get('engines');
    calls.push(engine);
    const rows = [['院 (kanji)', '院'], ['Other', 'Related'], ['Museum', '故宫博物院'],
      ['故宫博物院', 'Museum'], ['故宫博物院展览', 'Exhibition']];
    return { number_of_results: rows.length, results: rows.map(([title, content], i) =>
      ({ engine, title, content, category: 'general', url: 'https://example.org/page/' + i })) };
  };
  const env = { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_GENERAL: 's1search',
    WAG_SEARCH_EXPLICIT_GENERAL: 'grokipedia,unlisted' };
  const { search } = await searchFixture(t, backend, env);
  const query = '故宫博物院';
  const ordinary = await search({ query });
  assert.equal(ordinary.structuredContent.results[0].title, '院 (kanji)');
  const reference = await search({ query, engines: 'grokipedia' });
  assert.deepEqual(reference.structuredContent.results.map(row => row.title),
    ['故宫博物院', '故宫博物院展览', 'Museum']);
  assert.equal(reference.structuredContent.number_of_results, 3);
  assert.deepEqual(reference.structuredContent.filtered_reasons,
    { single_character_entry: 1, insufficient_reference_overlap: 1 });
  for (const term of ['院', 'kanji', '院 kanji']) {
    const single = await search({ query: term, engines: 'grokipedia' });
    assert.equal(single.structuredContent.results[0].title, '院 (kanji)');
  }
  const unknown = await search({ query, engines: 'unlisted' });
  assert.equal(unknown.structuredContent.error.kind, 'search_engine_not_allowed');
  const disabled = await searchFixture(t, backend, { ...env, WAG_SEARCH_ENGINE_POOL_GENERAL: '' });
  const denied = await disabled.search({ query });
  assert.equal(denied.structuredContent.error.kind, 'search_engine_pool_empty');
  assert.deepEqual(calls, ['s1search', ...Array(4).fill('grokipedia')]);
});

test('mixed reference searches rank only Grokipedia slots and preserve other engines', async t => {
  const rows = [
    ['s1search', '院 (kanji)'], ['grokipedia', '国立故宮博物院'], ['s1search', 'Museum'],
    ['grokipedia', '院 (kanji)'], ['grokipedia', 'Exhibition', '故宫博物院'],
    ['s1search', 'Gallery'], ['grokipedia', '故宫博物院'],
    ['grokipedia', '迷宫 (song)'], ['grokipedia', '終物語 (novel)'], ['grokipedia', '整体院'],
    ['grokipedia', '故宫', '物院'],
  ].map(([engine, title, content = 'Text'], i) => ({ engine, title, content, url: 'https://example.org/' + i }));
  const calls = [];
  const { search } = await searchFixture(t, (_, params) => {
    calls.push(params.get('engines'));
    return { results: rows, number_of_results: 99 };
  }, { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_GENERAL: 's1search',
    WAG_SEARCH_EXPLICIT_GENERAL: 'grokipedia' });
  const engines = 's1search,grokipedia';
  const response = (await search({ query: '故宫博物院', engines })).structuredContent;
  assert.deepEqual(response.results.map(row => row.url), [0, 6, 2, 4, 5, 1].map(i => rows[i].url));
  assert.deepEqual(response.filtered_reasons, { single_character_entry: 1, insufficient_reference_overlap: 4 });
  assert.equal(response.number_of_results, 6);
  const single = (await search({ query: '院', engines })).structuredContent;
  assert.deepEqual(single.results.map(row => row.url), rows.map(row => row.url));
  assert.deepEqual(calls, [engines, engines]);
});

test('specialist image engines require explicit selection and never expand an empty default', { timeout: 60000 }, async t => {
  const calls = [];
  const backend = (_, params) => {
    calls.push(params.get('engines'));
    return { results: [] };
  };
  const env = { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_IMAGES: 'naver images,selfhst icons',
    WAG_SEARCH_DEFAULT_IMAGES: 'naver images,unlisted' };
  const input = { query: 'docker', categories: 'images' };
  const first = await searchFixture(t, backend, env);
  assert.equal((await first.search(input)).structuredContent.zero_result_reason, 'upstream_empty');
  await first.search({ ...input, engines: 'SELFHST ICONS' });
  const denied = await first.search({ ...input, engines: 'unlisted' });
  assert.equal(JSON.parse(denied.content[0].text).error.kind, 'search_engine_not_allowed');
  const second = await searchFixture(t, backend, { ...env, WAG_SEARCH_DEFAULT_IMAGES: '' });
  const empty = await second.search(input);
  assert.equal(JSON.parse(empty.content[0].text).error.kind, 'search_engine_pool_empty');
  await second.search({ ...input, engines: 'selfhst icons' });
  assert.deepEqual(calls, ['naver images', 'selfhst icons', 'selfhst icons']);
});

test('default image pool preserves photos and SVG icons with distinct thumbnail availability', { timeout: 30000 }, async t => {
  const requests = [];
  const photo = { title: 'Mountain photo', category: 'images', engine: 'naver images',
    url: 'https://photos.example/item/1', img_src: 'https://cdn.example/photo.jpg',
    thumbnail_src: 'https://cdn.example/small.jpg' };
  const icon = { title: 'Mountain icon', category: 'images', engine: 'iconify',
    url: 'https://icons.example/mountain.svg', img_src: 'https://icons.example/mountain.svg' };
  const { search } = await searchFixture(t, (_, params) => {
    requests.push(params);
    return { results: [icon, photo] };
  }, { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_IMAGES: 'naver images,iconify' });
  const result = await search({ query: 'mountain', categories: 'images' });
  assert.notEqual(result.isError, true, JSON.stringify(result));
  assert.equal(requests.length, 1);
  assert.equal(requests[0].get('engines'), 'naver images,iconify');
  assert.equal(requests[0].has('categories'), false);
  const rows = result.structuredContent.results;
  assert.equal(rows.length, 2);
  for (const item of [photo, icon]) {
    const row = rows.find(entry => entry.engine === item.engine);
    assert.equal(row.url, item.url);
    assert.equal(row.image_url, item.img_src);
    assert.equal(row.source_page_url, item === photo ? photo.url : null);
    assert.equal(row.thumbnail_url, item.thumbnail_src);
  }
});

test('image dedup prefers a distinct source page regardless of order or snippet length', async t => {
  const direct = { title: 'Icon', engine: 'iconify', category: 'images', content: 'Extra detail'.repeat(40),
    img_src: 'https://cdn.example/icon.svg', url: 'https://cdn.example/icon.svg?utm_source=demo#icon' };
  const page = { ...direct, engine: 'naver images', url: 'https://example.org/collection', content: '' };
  let results = [direct, page];
  const { search } = await searchFixture(t, () => ({ results }),
    { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_IMAGES: 'naver images,iconify' });
  for (const pair of [[direct, page], [page, direct]]) {
    results = pair;
    const output = await search({ query: 'icon', categories: 'images' });
    assert.equal(output.structuredContent.image_counts.duplicates, 1);
    const [item] = output.structuredContent.results;
    assert.equal(item.source_page_url, page.url);
    assert.equal(item.image_url, direct.img_src);
    assert.equal(item.engine, page.engine);
  }
});

test('protected image results require matching producer counts before deduplication', { timeout: 30000 }, async t => {
  const hit = { engine: 'iconify', category: 'images', title: 'Home', url: 'https://example.org/home',
    img_src: 'https://example.org/home.svg' };
  const ok = engine('admitted', { engine: 'iconify', category: 'images', outcome: 'ok', result_count: 1 });
  const spare = { ...ok, engine: 'uxwing', result_count: 4 };
  let body;
  const fixture = await searchFixture(t, () => body,
    { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_IMAGES: 'iconify,uxwing' });
  const request = { query: 'home', categories: 'images' };
  const invalid = [
    [{ ...ok, outcome: 'empty', result_count: 0 }, [hit]],
    [{ ...ok, category: 'general' }, [hit]],
    [{ ...ok, deadline_exceeded: true }, [hit]],
    [{ ...ok, result_count: null }, [hit]],
    [{ ...ok, result_count: 0 }, [hit]],
    [engine('skipped', { engine: 'iconify', category: 'images' }), [hit]],
    [ok, [hit, hit]],
  ];
  for (const [producer, results] of invalid) {
    body = { results, outbound_protection: summary('complete', [producer, spare]) };
    const reply = await fixture.search(request);
    assert.equal(reply.isError, true);
    assert.equal(reply.structuredContent.blocked_reason, 'provenance_error');
    assert.equal(reply.structuredContent.retryable, false);
    assert.equal(reply.structuredContent.results, undefined);
  }
  const timeout = { ...spare, outcome: 'timeout', result_count: null };
  body = { results: [hit], outbound_protection: summary('partial', [ok, timeout]) };
  const partial = await fixture.search(request);
  assert.equal(partial.structuredContent.degraded, true);
  assert.equal(partial.structuredContent.results[0].image_url, hit.img_src);
  assert.equal(fixture.calls(), invalid.length + 1);
});

test('web_search returns safe structured image URLs for image-category results', { timeout: 30000 }, async t => {
  const requests = [];
  const item = { title: 'Fixture image', url: 'https://images.example/item/1',
    content: '', engine: 'artic', category: 'images', img_src: '/full.jpg', thumbnail_src: 'https://cdn.example/thumb.jpg' };
  const { search } = await searchFixture(t, (_, params) => {
    requests.push(params);
    return { results: [item, { ...item, title: '', img_src: '/second.jpg' },
      { ...item, engine: 'other', img_src: '/unexpected.jpg' }, { ...item, img_src: 'javascript:bad' },
      { ...item, category: 'news', img_src: '/news.jpg' }] };
  }, { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_IMAGES: 'artic,openverse' });
  for (const args of [{ categories: 'images', engines: 'yandex' }, { categories: 'news,images' }, { engines: 'artic' }]) {
    const refused = await search({ query: 'OpenAI', ...args });
    assert.equal(refused.isError, true);
  }
  const result = await search({ query: 'OpenAI', categories: 'images', engines: 'artic' });
  assert.notEqual(result.isError, true, JSON.stringify(result));
  assert.equal(requests.length, 1);
  assert.equal(requests[0].get('engines'), 'artic');
  assert.equal(requests[0].has('categories'), false);
  assert.equal(result.structuredContent.results.length, 2);
  assert.equal(result.structuredContent.results[1].title, 'second.jpg');
  assert.equal(result.structuredContent.results[0].image_url, 'https://images.example/full.jpg');
  assert.equal(result.structuredContent.results[0].thumbnail_url, 'https://cdn.example/thumb.jpg');
  assert.equal(result.structuredContent.results[0].image_alt, 'Fixture image');
  assert.deepEqual(result.structuredContent.image_counts, {
    received: 5, selected: 3, invalid: 1, duplicates: 0, over_limit: 0, filtered: 0, returned: 2,
  });
});

test('image accounting distinguishes origin placeholders, duplicates and the result limit', { timeout: 30000 }, async t => {
  const item = { title: 'Tree', engine: 'openclipart', category: 'images', url: 'https://openclipart.org/detail/1' };
  const photos = Array.from({ length: 21 }, (_, i) => ({ ...item, img_src: '/image/' + i + '.svg' }));
  const { search } = await searchFixture(t, () => ({
    results: [{ ...item, img_src: 'https://openclipart.org' },
      { ...item, img_src: 'https://openclipart.org/', image_url: photos[0].img_src,
        thumbnail_src: '', thumbnail_url: '/thumb/0.png' }, ...photos.slice(1), ...photos.slice(0, 10)],
  }), { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_IMAGES: 'openclipart' });
  const response = await search({ query: 'tree', categories: 'images' });
  assert.notEqual(response.isError, true, JSON.stringify(response));
  assert.deepEqual(response.structuredContent.image_counts, {
    received: 32, selected: 32, invalid: 1, duplicates: 10, over_limit: 1, filtered: 0, returned: 20,
  });
  assert.equal(response.structuredContent.results.length, 20);
  assert.equal(response.structuredContent.results[0].image_url, 'https://openclipart.org/image/0.svg');
  assert.equal(response.structuredContent.results[0].thumbnail_url, 'https://openclipart.org/thumb/0.png');
  assert.ok(response.structuredContent.results.every(row => row.image_url.startsWith('https://openclipart.org/image/')));
});

test('web_search preserves filtered-result, dropped-time-range and engine-failure diagnostics', { timeout: 30000 }, async t => {
  let calls = 0;
  const { search } = await searchFixture(t, () => {
    calls += 1;
    if (calls === 1) return { results: [], number_of_results: 0, unresponsive_engines: [['yandex', 'timeout']] };
    return {
      results: [
        { title: '404 Not Found', url: 'https://publisher.example/missing', content: '' },
        { title: 'Detailed report on the event', url: 'https://publisher.example/2026/10/09/report',
          content: 'The full story of the event.', engine: 'quark' },
      ],
      number_of_results: 2,
      unresponsive_engines: [['yandex', 'timeout']],
    };
  });

  const result = await search({ query: 'report', time_range: 'day' });
  assert.notEqual(result.isError, true, JSON.stringify(result));
  assert.equal(calls, 2);
  assert.equal(result.structuredContent.filtered_out, 1);
  assert.deepEqual(result.structuredContent.filtered_reasons, { http_error_page: 1 });
  assert.equal(result.structuredContent.time_range, 'day');
  assert.equal(result.structuredContent.time_range_applied, false);
  assert.equal(result.structuredContent.time_range_enforced, false);
  assert.match(result.structuredContent.time_range_note, /retry dropped it/);
  assert.deepEqual(result.structuredContent.unresponsive_engines, [['yandex', 'timeout']]);
  assert.deepEqual(result.structuredContent.failure_classes, { timeout: 1 });
});

test('web_search advertises the news_mode union and the verified-only controls in its tool schema', { timeout: 30000 }, async t => {
  const { client } = await searchFixture(t);
  const { tools } = await client.listTools();
  const schema = tools.find(tool => tool.name === 'web_search').inputSchema;
  assert.deepEqual(schema.properties.time_range.enum, ['day', 'week', 'month', 'year']);

  // SPEC #78: `news_mode` is a backward-compatible union, not a bare boolean — the old boolean
  // contract stays accepted while "ranked"/"verified" select the explicit modes.
  const mode = schema.properties.news_mode;
  const variants = mode.anyOf ?? mode.oneOf ?? [mode];
  assert.ok(variants.some(item => item.type === 'boolean'), `the legacy boolean must stay accepted: ${JSON.stringify(mode)}`);
  for (const literal of ['ranked', 'verified']) {
    assert.ok(variants.some(item => (item.const ?? item.enum?.[0]) === literal), `${literal} must be accepted: ${JSON.stringify(mode)}`);
  }
  assert.equal(mode.optional ?? true, true);

  const outputSchema = tools.find(tool => tool.name === 'web_search').outputSchema;
  const coverage = outputSchema.properties.publication_date_coverage.properties;
  assert.match(coverage.search_engine_claims.description, /engine/i);
  assert.match(coverage.page_verified.description, /page/i);

  // The verified-only controls are advertised and bounded at the tool boundary.
  assert.deepEqual(schema.properties.news_source.enum, ['searxng', 'feeds', 'gdelt', 'hybrid']);
  assert.deepEqual(schema.properties.news_window.enum, ['rolling_24h', 'calendar_today']);
  assert.deepEqual(schema.properties.news_render.enum, ['never', 'auto']);
  assert.equal(schema.properties.news_min_sources.maximum, 4);
  assert.equal(schema.properties.news_max_reads.maximum, 8);
});

test('web_search verified mode fails closed at the MCP boundary without inventing results', { timeout: 30000 }, async t => {
  const { search } = await searchFixture(t);

  // `feeds` has no wired catalog: the recall must not be dressed up as feed candidates, and the
  // fail-closed reason has to survive the output-schema validation.
  const feeds = await search({ query: 'report', news_mode: 'verified', news_source: 'feeds', news_max_reads: 0 });
  assert.notEqual(feeds.isError, true, JSON.stringify(feeds));
  const feedsPayload = feeds.structuredContent;
  assert.equal(feedsPayload.news_mode, true);
  const feedsSummary = feedsPayload.news_verification;
  assert.equal(feedsSummary.mode, 'verified');
  assert.equal(feedsSummary.source, 'feeds');
  assert.equal(feedsSummary.render, 'never');
  assert.equal(feedsSummary.status, 'no_verified_result');
  assert.equal(feedsSummary.candidate_count, 2, 'the full deduped recall set is reported');
  assert.equal(feedsSummary.read_attempts, 0);
  assert.equal(feedsSummary.unread_count, 2);
  assert.equal(feedsSummary.verified_count, 0);
  assert.deepEqual(feedsSummary.source_failures, [{ source: 'feeds', code: 'catalog_empty', retryable: false }]);
  assert.deepEqual(feedsSummary.read_failures, []);
  assert.deepEqual(feedsPayload.results, [], 'unverifiable candidates never reach the verified result set');
  // The text channel carries the same diagnosis as structuredContent.
  assert.deepEqual(JSON.parse(feeds.content[0].text).news_verification.source_failures, feedsSummary.source_failures);

  // `news_render=auto` has no wired auto read path: it is refused explicitly instead of being
  // silently answered by the lightweight reader it did not ask for.
  const auto = await search({ query: 'report', news_mode: 'verified', news_render: 'auto', news_min_sources: 1 });
  assert.notEqual(auto.isError, true, JSON.stringify(auto));
  const autoSummary = auto.structuredContent.news_verification;
  assert.equal(autoSummary.render, 'auto');
  assert.equal(autoSummary.read_attempts, 0);
  assert.equal(autoSummary.status, 'no_verified_result');
  assert.deepEqual(auto.structuredContent.results, []);
  assert.ok(autoSummary.source_failures.some(item => item.source === 'render' && item.code === 'render_auto_unsupported'));

  // A normal or ranked search still never grows a verified block.
  const ranked = await search({ query: 'report', news_mode: 'ranked' });
  assert.notEqual(ranked.isError, true, JSON.stringify(ranked));
  assert.equal(Object.hasOwn(ranked.structuredContent, 'news_verification'), false);
});
