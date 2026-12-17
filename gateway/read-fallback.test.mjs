import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs/promises';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import zlib from 'node:zlib';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const token = 'offline-read-fallback-fixture-only-not-live-0000';

async function listen(server) {
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return server.address().port;
}

// This host's dynamic port range can include ports undici refuses to fetch
// ("bad port"), which would make the gateway's own Crawl4AI fetch flaky. Re-roll
// until we hold a port both node core and undici accept.
const UNDICI_BAD_PORTS = new Set([0, 1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43, 53, 69, 77, 79, 87, 95, 101, 102, 103, 104, 109, 110, 111, 113, 115, 117, 119, 123, 135, 137, 139, 143, 161, 179, 389, 427, 465, 512, 513, 514, 515, 526, 530, 531, 532, 540, 548, 554, 556, 563, 587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080]);
async function usablePort() {
  for (let attempt = 0; attempt < 25; attempt++) {
    const server = http.createServer();
    const port = await listen(server);
    await new Promise(resolve => server.close(resolve));
    if (!UNDICI_BAD_PORTS.has(port)) return port;
  }
  throw new Error('could not allocate a proxyable port');
}

function reply(socket, spec) {
  const payload = Buffer.from(spec.body ?? '', 'utf8');
  const headers = { ...(spec.headers ?? {}) };
  let body = payload;
  if (spec.gzip) { body = zlib.gzipSync(payload); headers['content-encoding'] = 'gzip'; }
  headers['content-length'] = String(body.length);
  headers['connection'] = 'close';
  const headerText = Object.entries(headers).map(([name, value]) => `${name}: ${value}`).join('\r\n');
  socket.end(Buffer.concat([Buffer.from(`HTTP/1.1 ${spec.status} ${spec.statusText ?? 'Status'}\r\n${headerText}\r\n\r\n`, 'latin1'), body]));
}

function parseHead(buffer) {
  const end = buffer.indexOf('\r\n\r\n');
  if (end < 0) return null;
  const lines = buffer.subarray(0, end).toString('latin1').split('\r\n');
  const headers = {};
  for (const line of lines.slice(1)) {
    const index = line.indexOf(':');
    if (index > 0) headers[line.slice(0, index).trim().toLowerCase()] = line.slice(index + 1).trim();
  }
  return { rest: buffer.subarray(end + 4), requestLine: lines[0], headers };
}

async function fixture(t, { dns, evidencePolicy } = {}) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'wag-read-fallback-'));
  const artifactDir = path.join(root, 'artifacts');
  await fs.mkdir(artifactDir);
  t.after(() => fs.rm(root, { recursive: true, force: true }));

  // The pinned CONNECT target never leaves this fixture: record the identity the
  // gateway presents, then answer with the configured origin response.
  let originResponse = { status: 200, headers: { 'content-type': 'text/html; charset=utf-8' }, body: '<article>identity</article>' };
  const received = [];
  // A CONNECT reply is assembled from raw bytes; build the CRLF sequence at runtime
  // so the fixture source stays free of embedded control characters.
  const crlf = String.fromCharCode(13, 10);
  // When set, the proxy answers CONNECT with this status instead of establishing a
  // tunnel: the shape of the local egress limiter's synthesized reply.
  let proxyConnect = null;
  const proxyConnects = [];
  const proxy = http.createServer();
  proxy.on('connect', (req, socket) => {
    socket.on('error', () => {});
    if (proxyConnect) {
      proxyConnects.push({ authority: req.url });
      const headers = Object.entries(proxyConnect.headers ?? {}).map(([name, value]) => `${name}: ${value}`).join(crlf);
      socket.end(`HTTP/1.1 ${proxyConnect.status} ${proxyConnect.statusText ?? 'Status'}${crlf}${headers}${crlf}${crlf}`);
      return;
    }
    socket.write('HTTP/1.1 200 Connection Established\r\n\r\n');
    let buffer = Buffer.alloc(0);
    const onData = chunk => {
      buffer = Buffer.concat([buffer, chunk]);
      const parsed = parseHead(buffer);
      if (!parsed) return;
      socket.removeListener('data', onData);
      received.push({ authority: req.url, requestLine: parsed.requestLine, headers: parsed.headers });
      const spec = typeof originResponse === 'function' ? originResponse(req.url, parsed.headers) : originResponse;
      reply(socket, spec);
    };
    socket.on('data', onData);
  });

  let crawlResponse = { status: 200, body: JSON.stringify({ results: [{ markdown: 'Rendered markdown body.', status_code: 200 }] }) };
  const crawlRequests = [];
  let searchRecall = [];
  const crawler = http.createServer((req, res) => {
    if (req.url.startsWith('/search')) { res.writeHead(200, { 'content-type': 'application/json' }); res.end(JSON.stringify({ results: searchRecall })); return; }
    const chunks = [];
    req.on('data', chunk => chunks.push(chunk));
    req.on('end', () => {
      crawlRequests.push({ path: req.url, body: Buffer.concat(chunks).toString('utf8') });
      res.writeHead(crawlResponse.status, { 'content-type': 'application/json' });
      res.end(crawlResponse.body);
    });
  });

  const proxyPort = await usablePort();
  await new Promise((resolve, reject) => { proxy.once('error', reject); proxy.listen(proxyPort, '127.0.0.1', resolve); });
  const crawlerPort = await usablePort();
  await new Promise((resolve, reject) => { crawler.once('error', reject); crawler.listen(crawlerPort, '127.0.0.1', resolve); });
  const sockets = new Set();
  for (const server of [proxy, crawler]) {
    server.on('connection', socket => { sockets.add(socket); socket.on('close', () => sockets.delete(socket)); });
    t.after(() => { for (const socket of sockets) socket.destroy(); server.close(); });
  }

  const gatewayPort = await usablePort();

  // Substitute external DNS only; CONNECT pinning and extraction stay production code.
  const preload = path.join(root, 'offline.mjs');
  await fs.writeFile(preload, `
    import dns from 'node:dns/promises';
    import net from 'node:net';
    const configured = JSON.parse(process.env.WAG_FIXTURE_DNS ?? '{}');
    const calls = new Map();
    dns.lookup = async name => {
      const call = (calls.get(name) ?? 0) + 1;
      calls.set(name, call);
      const sets = configured[name] ?? [['8.8.8.8']];
      const chosen = sets[Math.min(call - 1, sets.length - 1)];
      return chosen.map(address => ({ address, family: net.isIP(address) }));
    };
  `);
  const child = spawn(process.execPath, ['--import', pathToFileURL(preload).href, path.join(moduleDir, 'server.mjs')], {
    cwd: moduleDir,
    env: {
      PATH: process.env.PATH, SystemRoot: process.env.SystemRoot,
      GATEWAY_TOKEN: token, GATEWAY_HOST: '127.0.0.1', GATEWAY_BIND_HOST: '127.0.0.1',
      GATEWAY_ALLOWED_HOSTS: '127.0.0.1', GATEWAY_PORT: String(gatewayPort),
      CRAWL4AI_URL: `http://127.0.0.1:${crawlerPort}`, CRAWL4AI_TOKEN: token,
      SEARXNG_URL: `http://127.0.0.1:${crawlerPort}`,
      EGRESS_PROXY: `http://127.0.0.1:${proxyPort}`, ARTIFACT_DIR: artifactDir,
      EVAL_REPORT_DIR: path.join(root, 'reports'),
      WAG_FIXTURE_DNS: JSON.stringify(dns ?? {}),
      ...(evidencePolicy ? { WAG_SEARCH_EVIDENCE_POLICY: evidencePolicy } : {}),
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let logs = '';
  child.stdout.on('data', chunk => { logs += chunk; });
  child.stderr.on('data', chunk => { logs += chunk; });
  t.after(async () => { if (child.exitCode === null) { child.kill(); await once(child, 'exit'); } });
  await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(`gateway startup timed out: ${logs}`)), 10000);
    child.stdout.on('data', chunk => { if (chunk.toString().includes('listening on')) { clearTimeout(timer); resolve(); } });
    child.once('exit', code => { clearTimeout(timer); reject(new Error(`gateway exited ${code}: ${logs}`)); });
  });

  const client = new Client({ name: 'offline-read-fallback', version: '1.0.0' });
  await client.connect(new StreamableHTTPClientTransport(new URL(`http://127.0.0.1:${gatewayPort}/mcp`), {
    requestInit: { headers: { authorization: `Bearer ${token}` } },
  }));
  t.after(() => client.close());

  return {
    received,
    proxyConnects,
    crawlRequests,
    setOrigin(value) { originResponse = value; },
    setCrawl(value) { crawlResponse = value; },
    setRecall(value) { searchRecall = value; },
    async search(input) {
      const result = await client.callTool({ name: 'web_search', arguments: input }, undefined, { timeout: 8000 });
      return { result, payload: result.structuredContent ?? JSON.parse(result.content[0].text) };
    },
    setProxyConnect(value) { proxyConnect = value; },
    async read(url, render = 'auto', output = 'markdown') {
      const result = await client.callTool({ name: 'web_read', arguments: { url, render, output } }, undefined, { timeout: 8000 });
      return { result, payload: result.structuredContent ?? JSON.parse(result.content[0].text) };
    },
  };
}

const longArticle = length => `<html><head><title>Identity page</title></head><body><article>${'evidence '.repeat(length)}</article></body></html>`;

test('opt-in page policy reaches lightweight MCP read evidence and matching text output', { timeout: 20000 }, async t => {
  const gateway = await fixture(t, { evidencePolicy: 'spec82_page_only' });
  const instant = new Date(Date.now() - 60000).toISOString();
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html' }, body: `<meta property="article:published_time" content="${instant}"><article>Publisher report</article>` });
  const { result, payload } = await gateway.read('http://publisher.example.test/article', 'never');
  assert.notEqual(result.isError, true);
  assert.equal(payload.policy, 'spec82_page_only');
  assert.equal(payload.state, 'verified');
  assert.equal(payload.date_level, 'E1');
  assert.equal(payload.spec82_evidence.evidence_url, payload.url);
  assert.deepEqual(JSON.parse(result.content[0].text), payload);
});

test('page-only MCP proof binds embedded publication entities and canonical to the actual final page', { timeout: 30000 }, async t => {
  const gateway = await fixture(t, { evidencePolicy: 'spec82_page_only' });
  const instant = new Date(Date.now() - 60000).toISOString();
  const other = 'http://publisher.example.test/other';
  const variants = [{ url: other }, { '@id': `${other}#article` }, { mainEntityOfPage: other }, { mainEntityOfPage: { '@id': other } }];
  for (let index = 0; index < variants.length; index++) {
    const url = `http://publisher.example.test/current-${index}`;
    const entity = { '@type': 'NewsArticle', ...variants[index], datePublished: instant };
    gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html' },
      body: `<script type="application/ld+json">${JSON.stringify(entity)}</script><article>Undated current report</article>` });
    const { payload } = await gateway.read(url, 'never');
    assert.equal(payload.state, 'unknown');
    assert.equal(payload.published_at, null);
    gateway.setRecall([{ title: 'Current report', url, content: 'Discovery claim' }]);
    const search = await gateway.search({ query: 'report', news_mode: 'verified', news_min_sources: 1 });
    assert.deepEqual(search.payload.results, []);
    assert.equal(search.payload.news_verification.verified_count, 0);
  }
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html' }, body: `<link rel="canonical" href="${other}"><meta property="article:published_time" content="${instant}">` });
  assert.equal((await gateway.read('http://publisher.example.test/canonical-mismatch', 'never')).payload.state, 'unknown');
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html' }, body: `<meta property="og:url" content="${other}"><meta property="article:published_time" content="${instant}">` });
  assert.equal((await gateway.read('http://publisher.example.test/og-mismatch', 'never')).payload.state, 'unknown');
  const finalUrl = 'http://publisher.example.test/final-matching';
  const matching = { '@type': 'NewsArticle', url: finalUrl, '@id': `${finalUrl}#article`, mainEntityOfPage: { '@id': finalUrl }, datePublished: instant };
  const html = `<link rel="canonical" href="${finalUrl}"><meta property="og:url" content="${finalUrl}"><script type="application/ld+json">${JSON.stringify(matching)}</script><article>Own report</article>`;
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html' }, body: html });
  assert.equal((await gateway.read(finalUrl, 'never')).payload.state, 'verified');
  gateway.setRecall([{ title: 'Own report', url: finalUrl, content: 'Discovery claim' }]);
  assert.equal((await gateway.search({ query: 'report', news_mode: 'verified', news_min_sources: 1 })).payload.results.length, 1);
  gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{ status_code: 200, redirected_url: finalUrl, html, markdown: 'Own report' }] }) });
  const redirected = await gateway.read('http://publisher.example.test/old-alias', 'always');
  assert.equal(redirected.payload.state, 'verified');
  assert.equal(redirected.payload.url, finalUrl);
  const renderedUrl = 'http://publisher.example.test/rendered-current';
  const unrelated = `<script type="application/ld+json">${JSON.stringify({ '@type': 'NewsArticle', url: other, datePublished: instant })}</script><article>Undated current report</article>`;
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html' }, body: '<article>Undated shell</article>' });
  gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{ status_code: 200, url: renderedUrl, html: unrelated, markdown: 'Current report' }] }) });
  assert.equal((await gateway.read(renderedUrl, 'always')).payload.state, 'unknown');
  gateway.setRecall([{ title: 'Current report', url: renderedUrl, content: 'Discovery claim' }]);
  assert.deepEqual((await gateway.search({ query: 'report', news_mode: 'verified', news_render: 'auto', news_min_sources: 1 })).payload.results, []);
});

test('page policy uses successful rendered HTML and validated final identity for forced, auto and artifact reads', { timeout: 30000 }, async t => {
  const gateway = await fixture(t, { evidencePolicy: 'spec82_page_only' });
  const instant = new Date(Date.now() - 60000).toISOString();
  for (const [render, output, originStatus] of [['always', 'markdown', 200], ['auto', 'markdown', 200], ['auto', 'markdown', 403], ['always', 'screenshot', 200], ['always', 'pdf', 200]]) {
    gateway.setOrigin({ status: originStatus, headers: { 'content-type': 'text/html' }, body: '<article>Undated lightweight shell</article>' });
    gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{ status_code: 200, url: 'http://publisher.example.test/final', html: `<meta property="article:published_time" content="${instant}"><article>Rendered page</article>`, markdown: 'Rendered page', screenshot: Buffer.from('image').toString('base64'), pdf: Buffer.from('document').toString('base64') }] }) });
    const { result, payload } = await gateway.read('http://publisher.example.test/article', render, output);
    assert.notEqual(result.isError, true, JSON.stringify(payload));
    assert.equal(payload.renderer, 'crawl4ai');
    assert.equal(payload.policy, 'spec82_page_only');
    assert.equal(payload.state, 'verified');
    assert.equal(payload.published_at, instant);
    assert.equal(payload.url, 'http://publisher.example.test/final');
    assert.equal(payload.source.url, payload.url);
    assert.equal(payload.spec82_evidence.evidence_url, payload.url);
    assert.deepEqual(JSON.parse(result.content[0].text), payload);
    if (output !== 'markdown') assert.ok(payload.artifact);
  }
});

test('ScienceNet OG placeholder needs both article markers and agreement from every other identity', { timeout: 30000 }, async t => {
  const gateway = await fixture(t, { evidencePolicy: 'spec82_page_only' });
  const alias = 'http://publisher.example.test/alias';
  const url = 'https://news.sciencenet.cn/htmlnews/2026/10/123.shtm';
  const instant = new Date(Date.now() - 60000).toISOString();
  const field = '<input id="myurl" name="myurl" type="hidden" value="123">';
  const link = '<a href="/html/comment.aspx?id=123">讨论</a>';
  const markers = field + link;
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html' }, body: '<article>Shell</article>' });
  const render = (body, finalUrl = url, date = `<meta property="article:published_time" content="${instant}">`) => {
    const html = `<meta property="og:url" content="[path]">${date}${body}`;
    gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{
      status_code: 200, url: alias, redirected_url: finalUrl, html, markdown: 'Publisher report',
    }] }) });
  };
  render(markers);
  const { payload } = await gateway.read(alias, 'always');
  assert.equal(payload.state, 'verified');
  assert.equal(payload.spec82_evidence.evidence_url, url);
  gateway.setRecall([{ title: 'Publisher report', url: alias, content: 'Recall claim' }]);
  const search = await gateway.search({ query: 'report', news_mode: 'verified', news_render: 'auto', news_min_sources: 1 });
  assert.equal(search.payload.news_verification.verified_count, 1);
  assert.equal(search.payload.results[0].spec82_evidence.evidence_url, url);
  render(markers, url, '<table id="content"><tr><td><div>来源：测试来源 发布时间：2026/10/13 9:26:14</div></td></tr></table>');
  const byline = await gateway.read(alias, 'always');
  assert.equal(byline.payload.precision, 'unknown-timezone');
  assert.equal(byline.payload.published_on, '2026-10-13');
  assert.equal(byline.payload.state, 'unknown');
  for (const [body, finalUrl] of [
    [field], [link], [markers + field], [markers + link], [markers, url.replace('123.', '456.')],
    [markers, url.replace('news.sciencenet.cn', 'other.example.test')],
    [markers + '<link rel="canonical" href="/other">'],
    [markers + '<meta property="OG:URL" content="/other">'],
    [markers + `<script type="application/ld+json">${JSON.stringify({
      datePublished: instant, mainEntityOfPage: { '@id': url, url: '/other' },
    })}</script>`],
  ]) {
    render(body, finalUrl);
    const rejected = await gateway.read(alias, 'always');
    assert.equal(rejected.payload.spec82_evidence.reason, 'publication_identity_mismatch');
    assert.equal(rejected.payload.state, 'unknown');
  }
});

test('page-only verified MCP search actually renders auto candidates without relaxing publisher identity', { timeout: 20000 }, async t => {
  const gateway = await fixture(t, { evidencePolicy: 'spec82_page_only' });
  const url = 'http://publisher.example.test/article';
  const instant = new Date(Date.now() - 60000).toISOString();
  gateway.setRecall([{ title: 'Publisher report', url, content: 'Recall claim' }]);
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html' }, body: '<article>Undated shell</article>' });
  gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{ status_code: 200, url, html: `<meta property="article:published_time" content="${instant}"><article>Publisher report</article>`, markdown: 'Publisher report' }] }) });
  const { result, payload } = await gateway.search({ query: 'report', news_mode: 'verified', news_render: 'auto', news_min_sources: 1 });
  assert.notEqual(result.isError, true, JSON.stringify(payload));
  assert.equal(payload.results.length, 1);
  assert.equal(payload.news_verification.render, 'auto');
  assert.equal(payload.news_verification.status, 'verified');
  assert.equal(gateway.crawlRequests.length, 1);
  assert.equal(payload.results[0].source.url, payload.results[0].spec82_evidence.evidence_url);
  assert.deepEqual(JSON.parse(result.content[0].text), payload);
});

test('page-only renderer missing HTML/status cannot prove a date and private final redirects are rejected', { timeout: 20000 }, async t => {
  const gateway = await fixture(t, { evidencePolicy: 'spec82_page_only' });
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html' }, body: '<article>Shell</article>' });
  for (const rendered of [{ status_code: 200, markdown: 'Published today, a retrieval-only claim' }, { html: '<meta property="article:published_time" content="2026-10-13T10:00:00Z">', markdown: 'No observed status' }]) {
    gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [rendered] }) });
    const { payload } = await gateway.read('http://publisher.example.test/article', 'always');
    assert.equal(payload.state, 'unknown');
    assert.equal(payload.published_at, null);
    assert.equal(payload.date_level, 'E5');
  }
  gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{ status_code: 200, redirected_url: 'http://127.0.0.1/private', html: '<article>Private</article>', markdown: 'Private' }] }) });
  const { result } = await gateway.read('http://publisher.example.test/article', 'always');
  assert.equal(result.isError, true);
});

test('lightweight reads send a browser request identity instead of a gateway user agent', { timeout: 20000 }, async t => {
  const gateway = await fixture(t);
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html; charset=utf-8' }, body: longArticle(150) });
  const { result, payload } = await gateway.read('http://identity.example.test/article', 'never');
  assert.notEqual(result.isError, true, JSON.stringify(result));
  assert.equal(payload.renderer, 'lightweight');
  assert.equal(gateway.received.length, 1);
  const [request] = gateway.received;
  assert.equal(request.authority, '8.8.8.8:80');
  assert.match(request.headers['user-agent'], /^Mozilla\/5\.0 .*Chrome\//);
  assert.doesNotMatch(request.headers['user-agent'], /WebAccessGateway|bot|crawl|spider/i);
  assert.match(request.headers['accept'], /text\/html/);
  assert.match(request.headers['accept-language'], /en-US/);
  assert.match(request.headers['accept-encoding'], /gzip/);
  assert.equal(request.headers['host'], 'identity.example.test');
});

test('lightweight reads decompress a gzip response and hash the decoded bytes', { timeout: 20000 }, async t => {
  const gateway = await fixture(t);
  const body = '<html><head><title>Compressed</title></head><body><article>Compressed public article body.</article></body></html>';
  gateway.setOrigin({ status: 200, gzip: true, headers: { 'content-type': 'text/html; charset=utf-8' }, body });
  const { result, payload } = await gateway.read('http://compressed.example.test/article', 'never');
  assert.notEqual(result.isError, true, JSON.stringify(result));
  assert.equal(payload.renderer, 'lightweight');
  assert.equal(payload.title, 'Compressed');
  assert.match(payload.markdown, /Compressed public article body/);
  assert.equal(payload.bytes, Buffer.byteLength(body));
  assert.equal(payload.content_hash, crypto.createHash('sha256').update(Buffer.from(body, 'utf8')).digest('hex'));
});

test('an oversized compressed response is rejected as too large rather than decoded', { timeout: 20000 }, async t => {
  const gateway = await fixture(t);
  const body = `<html><body><article>${'a'.repeat(6 * 1024 * 1024)}</article></body></html>`;
  gateway.setOrigin({ status: 200, gzip: true, headers: { 'content-type': 'text/html; charset=utf-8' }, body });
  const { result, payload } = await gateway.read('http://oversize.example.test/article', 'never');
  assert.equal(result.isError, true, JSON.stringify(result));
  assert.equal(payload.error.kind, 'response_too_large');
});

test('auto reads fall back to the renderer on bot-challenge statuses and keep complete evidence', { timeout: 30000 }, async t => {
  const cases = [
    [403, 'upstream_forbidden'], [401, 'upstream_http_error'],
    [406, 'upstream_http_error'], [429, 'upstream_rate_limited'],
  ];
  for (const [status, reason] of cases) {
    await t.test(`HTTP ${status} falls back with reason ${reason}`, async t => {
      const gateway = await fixture(t);
      gateway.setOrigin({ status, headers: { 'content-type': 'text/html' }, body: '<html><body>blocked</body></html>' });
      gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{ markdown: '# Rendered\n\nRecovered public article body.', status_code: 200 }] }) });
      const { result, payload } = await gateway.read('http://blocked.example.test/article', 'auto');
      assert.notEqual(result.isError, true, JSON.stringify(result));
      assert.equal(payload.renderer, 'crawl4ai');
      assert.equal(payload.url, 'http://blocked.example.test/article');
      assert.equal(typeof payload.trace_id, 'string');
      assert.deepEqual(payload.render_fallback, {
        occurred: true, from: 'lightweight', to: 'crawl4ai',
        reason, http_status: status, url: 'http://blocked.example.test/article',
      });
      // Final result evidence: renderer status, decoded Markdown, and the contract fields.
      assert.equal(payload.http_status, 200);
      assert.match(payload.markdown, /Recovered public article body/);
      assert.equal(payload.source.url, payload.url);
      assert.equal(payload.source.host, 'blocked.example.test');
      assert.equal(typeof payload.retrieved_at, 'string');
      assert.ok(payload.temporal_evidence.some(item => item.kind === 'retrieved_at'));
      assert.equal(payload.blocked_reason, null);
      assert.match(payload.content_hash, /^[a-f0-9]{64}$/);
      assert.equal(payload.bytes, Buffer.byteLength('# Rendered\n\nRecovered public article body.'));
      // The renderer received the validated final URL, not something invented.
      assert.equal(gateway.crawlRequests.length, 1);
      assert.deepEqual(JSON.parse(gateway.crawlRequests[0].body).urls, ['http://blocked.example.test/article']);
    });
  }
});

test('a fallback whose renderer also fails still reports renderer, fallback cause and final status', { timeout: 20000 }, async t => {
  const gateway = await fixture(t);
  gateway.setOrigin({ status: 403, headers: { 'content-type': 'text/html' }, body: 'forbidden' });
  gateway.setCrawl({ status: 502, body: 'renderer backend unavailable' });
  const { result, payload } = await gateway.read('http://blocked.example.test/article', 'auto');
  assert.equal(result.isError, true, JSON.stringify(result));
  assert.equal(payload.error.kind, 'render_backend_status');
  assert.equal(typeof payload.trace_id, 'string');
  assert.equal(payload.renderer, 'crawl4ai');
  assert.equal(payload.render_fallback.from, 'lightweight');
  assert.equal(payload.render_fallback.reason, 'upstream_forbidden');
  assert.equal(payload.render_fallback.http_status, 403);
  assert.equal(payload.http_status, 502);
  assert.equal(payload.blocked_reason, 'render_fallback_failed');
  assert.equal(gateway.crawlRequests.length, 1);
});

test('render: never stays authoritative and never falls back to the renderer', { timeout: 20000 }, async t => {
  const gateway = await fixture(t);
  gateway.setOrigin({ status: 403, headers: { 'content-type': 'text/html' }, body: 'forbidden' });
  const { result, payload } = await gateway.read('http://blocked.example.test/article', 'never');
  assert.equal(result.isError, true, JSON.stringify(result));
  assert.equal(payload.error.kind, 'upstream_http_status');
  assert.equal(payload.http_status, 403);
  assert.equal(payload.blocked_reason, 'upstream_forbidden');
  assert.equal(Object.hasOwn(payload, 'render_fallback'), false);
  assert.equal(Object.hasOwn(payload, 'renderer'), false);
  assert.equal(gateway.crawlRequests.length, 0);
});

test('auto reads do not fall back for non-bot-challenge failures', { timeout: 20000 }, async t => {
  for (const [status, reason] of [[404, 'upstream_http_error'], [500, 'upstream_server_error']]) {
    await t.test(`HTTP ${status} does not fall back`, async t => {
      const gateway = await fixture(t);
      gateway.setOrigin({ status, headers: { 'content-type': 'text/html' }, body: 'unavailable' });
      const { result, payload } = await gateway.read('http://broken.example.test/article', 'auto');
      assert.equal(result.isError, true, JSON.stringify(result));
      assert.equal(payload.http_status, status);
      assert.equal(payload.blocked_reason, reason);
      assert.equal(Object.hasOwn(payload, 'render_fallback'), false);
      assert.equal(gateway.crawlRequests.length, 0);
    });
  }
});

// A status the *local* egress proxy synthesizes is WAG's own limiter, not a bot
// challenge from the origin. Falling back to the renderer here would re-fetch the
// same URL through the same saturated proxy and deepen the overload (issue #51 D2
// self-harm), so the read must report the proxy's answer as-is.
test('a read throttled by the local egress proxy is reported, never sent to the renderer', { timeout: 30000 }, async t => {
  for (const [status, blocked_reason] of [[429, 'egress_proxy_rate_limited'], [403, 'egress_proxy_blocked']]) {
    await t.test(`egress proxy HTTP ${status}`, async t => {
      const gateway = await fixture(t);
      gateway.setProxyConnect({ status, headers: { 'retry-after': '5' } });
      const { result, payload } = await gateway.read('http://blocked.example.test/article', 'auto');
      assert.equal(result.isError, true, JSON.stringify(result));
      assert.equal(payload.error.kind, 'egress_proxy_status');
      assert.equal(payload.http_status, status);
      assert.equal(payload.blocked_reason, blocked_reason);
      assert.equal(payload.retry_after, '5');
      assert.equal(Object.hasOwn(payload, 'render_fallback'), false);
      assert.equal(Object.hasOwn(payload, 'renderer'), false);
      assert.equal(gateway.proxyConnects.length, 1, 'exactly one lightweight attempt');
      assert.equal(gateway.crawlRequests.length, 0, 'the renderer must never re-fetch through a saturated proxy');
    });
  }
});

test('a fallback target that stops being public is blocked before the renderer is asked', { timeout: 20000 }, async t => {
  const gateway = await fixture(t, { dns: { 'rebind.example.test': [['8.8.8.8'], ['127.0.0.1']] } });
  gateway.setOrigin({ status: 403, headers: { 'content-type': 'text/html' }, body: 'forbidden' });
  const { result, payload } = await gateway.read('http://rebind.example.test/article', 'auto');
  assert.equal(result.isError, true, JSON.stringify(result));
  assert.equal(payload.error.kind, 'ssrf_blocked');
  assert.equal(payload.blocked_reason, 'non_public_address');
  assert.equal(gateway.received.length, 1, 'only the initially checked, still-public attempt connects');
  assert.equal(gateway.crawlRequests.length, 0, 'the renderer must never receive a non-public target');
});

test('a fallback whose renderer still observes a block reports the final status, not a challenge page', { timeout: 20000 }, async t => {
  const gateway = await fixture(t);
  gateway.setOrigin({ status: 403, headers: { 'content-type': 'text/html' }, body: 'forbidden' });
  gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{ markdown: 'Please enable JS and disable any ad blocker', status_code: 401 }] }) });
  const { result, payload } = await gateway.read('http://blocked.example.test/article', 'auto');
  assert.equal(result.isError, true, JSON.stringify(result));
  assert.equal(payload.error.kind, 'upstream_http_status');
  assert.equal(payload.http_status, 401);
  assert.equal(payload.blocked_reason, 'upstream_http_error');
  assert.equal(payload.renderer, 'crawl4ai');
  assert.equal(payload.render_fallback.http_status, 403);
  assert.equal(payload.render_fallback.reason, 'upstream_forbidden');
  assert.equal(JSON.stringify(payload).includes('enable JS'), false, 'a challenge page is not returned as content');
});

test('a renderer that reports no status_code still returns a structured payload instead of an MCP protocol error', { timeout: 20000 }, async t => {
  const gateway = await fixture(t);
  gateway.setOrigin({ status: 403, headers: { 'content-type': 'text/html' }, body: 'forbidden' });
  // Crawl4AI may omit `status_code` entirely; the gateway must not synthesize an
  // HTTP figure, and must not emit `http_status: null` either — that value fails
  // readOutputSchema (`z.number().optional()`) and turns the read into a
  // protocol-level -32602 that hides every other evidence field (issue #51 D1).
  gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{ markdown: '# Rendered\n\nRecovered body without a status code.' }] }) });
  const { result, payload } = await gateway.read('http://blocked.example.test/article', 'auto');
  assert.notEqual(result.isError, true, JSON.stringify(result));
  assert.equal(payload.renderer, 'crawl4ai');
  assert.equal(Object.hasOwn(payload, 'http_status'), false, 'an unknown status is omitted, never null');
  assert.match(payload.markdown, /Recovered body without a status code/);
  assert.deepEqual(payload.render_fallback, {
    occurred: true, from: 'lightweight', to: 'crawl4ai',
    reason: 'upstream_forbidden', http_status: 403, url: 'http://blocked.example.test/article',
  });
  assert.equal(payload.blocked_reason, null);
  assert.equal(payload.source.host, 'blocked.example.test');
  assert.match(payload.content_hash, /^[a-f0-9]{64}$/);
  assert.equal(gateway.crawlRequests.length, 1);
});

test('render: always still renders and keeps evidence from the lightweight read', { timeout: 20000 }, async t => {
  const gateway = await fixture(t);
  gateway.setOrigin({ status: 200, headers: { 'content-type': 'text/html; charset=utf-8' }, body: longArticle(150) });
  gateway.setCrawl({ status: 200, body: JSON.stringify({ results: [{ markdown: 'Directly rendered body.', status_code: 200 }] }) });
  const { result, payload } = await gateway.read('http://direct.example.test/article', 'always');
  assert.notEqual(result.isError, true, JSON.stringify(result));
  assert.equal(payload.renderer, 'crawl4ai');
  assert.equal(payload.http_status, 200);
  assert.equal(Object.hasOwn(payload, 'render_fallback'), false);
  assert.match(payload.markdown, /Directly rendered body/);
  assert.equal(gateway.received.length, 1);
  assert.equal(gateway.crawlRequests.length, 1);
});
