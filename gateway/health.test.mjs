import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import http from 'node:http';
import { mkdtemp, writeFile, rm, readdir } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { pathToFileURL } from 'node:url';
import { createReadiness } from './readiness.mjs';
import { generalDefaultCount } from './search.mjs';
import { createEngineHealth, enginePoolConfig } from './engine-health.mjs';
import { waitForListening } from './test-fixtures/wait-for-listening.mjs';
import { listenHttp, reserveHttpPort } from './fixtures/safe-listen.mjs';

test('gateway fixture cleans partial setup after reservation allocation fails', async () => {
  const hooks = []; const servers = [];
  const before = (await readdir(os.tmpdir())).filter(name => name.startsWith('wag-health-')).sort();
  const cause = Object.assign(new Error('fixture invalid address'), { code: 'EADDRNOTAVAIL' });
  try {
    await assert.rejects(gatewayFixture({ after: hook => hooks.push(hook) }, { listenOptions: { listen: (server, options) => {
      servers.push(server);
      if (servers.length === 3) throw cause;
      return server.listen(options);
    } } }), error => error === cause);
  } finally {
    for (const hook of hooks) await hook();
  }
  assert.equal(servers.length, 3);
  for (const server of servers) assert.equal(server.listening, false);
  assert.deepEqual((await readdir(os.tmpdir())).filter(name => name.startsWith('wag-health-')).sort(), before);
});

const token = 'offline-gateway-token-'.repeat(3);
const crawlToken = 'offline-crawler-secret-'.repeat(3);
const validConfig = { categories: ['general'], engines: [{ name: 'bing', categories: ['general'] }] };
const identity = { version: 2, artifact_digest: 'a'.repeat(64), config_digest: 'c'.repeat(64) };
const registryDigest = 'b'.repeat(64);
const protectedConfig = { ...validConfig, outbound_protection: {
  ...identity, registry_digest: registryDigest, enabled: true, contract: 'wag.outbound.v2', admission: 'available', reason: null,
} };

async function listen(server, options) {
  return (await listenHttp(server, options)).url;
}

async function gatewayFixture(t, { config = validConfig, configDelayMs = 0, crawler = { ok: true, initialized: true, lifecycle: 'ready' }, proxyHang = false, requestTimeoutMs = 8000, env = {}, listenOptions = {} } = {}) {
  const counts = { config: 0, crawler: 0, crawl: 0, search: 0 };
  const backend = http.createServer((req, res) => {
    res.setHeader('content-type', 'application/json');
    if (req.url === '/config') {
      counts.config++;
      if (!configDelayMs) return res.end(JSON.stringify(config));
      const timer = setTimeout(() => res.end(JSON.stringify(config)), configDelayMs);
      res.once('close', () => clearTimeout(timer));
      return;
    }
    if (req.url.startsWith('/search')) counts.search++;
    if (req.url === '/mcp') { res.statusCode = 405; return res.end('{}'); }
    if (req.url === '/crawl') { counts.crawl++; res.statusCode = 500; return res.end('{}'); }
    if (req.url === '/readyz' || req.url === '/healthz') { counts.crawler++; return res.end(JSON.stringify(crawler)); }
    res.statusCode = 405; res.end('{}');
  });
  const proxy = http.createServer();
  const proxySockets = new Set();
  const proxyState = { active: 0, closed: 0 };
  proxy.on('connect', (_req, socket) => {
    proxySockets.add(socket); proxyState.active++;
    socket.once('close', () => { proxySockets.delete(socket); proxyState.active--; proxyState.closed++; });
    socket.on('end', () => socket.destroy());
    socket.resume();
    if (!proxyHang) socket.end('HTTP/1.1 503 Offline fixture\r\nConnection: close\r\n\r\n');
  });
  let directory; let reservation; let child; let exited; let logs = '';
  t.after(async () => {
    if (child) { child.kill(); await exited; }
    backend.closeAllConnections(); proxy.closeAllConnections();
    for (const socket of proxySockets) socket.destroy();
    await Promise.all([
      ...[backend, proxy].map(server => new Promise((resolve, reject) => server.close(error => error && error.code !== 'ERR_SERVER_NOT_RUNNING' ? reject(error) : resolve()))),
      reservation?.release(),
      directory ? rm(directory, { recursive: true, force: true }) : undefined,
    ]);
    assert.ok(!logs.includes(token) && !logs.includes(crawlToken), 'gateway logs must not contain tokens');
  });
  const backendUrl = await listen(backend, listenOptions);
  const proxyUrl = await listen(proxy, listenOptions);
  directory = await mkdtemp(path.join(os.tmpdir(), 'wag-health-'));
  const preload = path.join(directory, 'dns-fixture.mjs');
  // Only the isolated child resolves the fixed public connectivity probe offline.
  await writeFile(preload, `import dns from 'node:dns/promises';\nconst original = dns.lookup;\ndns.lookup = (host, options) => host === 'example.com' ? Promise.resolve([{address:'93.184.216.34',family:4}]) : original(host, options);\n`);
  reservation = await reserveHttpPort(listenOptions);
  const { port } = reservation;
  // Release immediately before spawn; this handoff is not an atomic port lock.
  await reservation.release();
  child = spawn(process.execPath, ['--import', pathToFileURL(preload).href, path.join(import.meta.dirname, 'server.mjs')], {
    env: { ...process.env, GATEWAY_HOST: '127.0.0.1', GATEWAY_BIND_HOST: '127.0.0.1', GATEWAY_ALLOWED_HOSTS: '127.0.0.1', GATEWAY_PORT: String(port), GATEWAY_TOKEN: token, GATEWAY_ALLOW_ANONYMOUS: undefined, CRAWL4AI_TOKEN: crawlToken, CRAWL4AI_URL: backendUrl, SEARXNG_URL: backendUrl, EGRESS_PROXY: proxyUrl, GATEWAY_PROBE_TIMEOUT_MS: undefined, ...env },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  child.stdout.on('data', chunk => { logs += chunk; });
  child.stderr.on('data', chunk => { logs += chunk; });
  exited = new Promise(resolve => child.once('close', resolve));
  const base = `http://127.0.0.1:${port}`;
  const request = (route, authenticated = true) => fetch(`${base}${route}`, { headers: authenticated ? { authorization: `Bearer ${token}` } : {}, signal: AbortSignal.timeout(requestTimeoutMs) });
  await waitForListening(child);
  return { base, request, counts, proxyState, logs: () => logs };
}

test('gateway readiness never dispatches a search or public CONNECT on cold or cached calls', async t => {
  for (let process = 0; process < 2; process++) {
    const { request, counts, proxyState } = await gatewayFixture(t, { proxyHang: true });
    const responses = await Promise.all(Array.from({ length: 4 }, () => request('/readyz')));
    for (const response of responses) {
      assert.equal(response.status, 503);
      const readiness = await response.json();
      assert.equal(readiness.core_ok, true);
      assert.equal(readiness.status, 'degraded');
      for (const name of ['searxng_search', 'egress_proxy']) {
        const dependency = readiness.dependencies.find(item => item.name === name);
        assert.equal(dependency.ok, false);
        assert.equal(dependency.status, 'not_checked');
        assert.equal(dependency.public_unknown, true);
      }
    }
    assert.deepEqual(counts, { config: 1, crawler: 1, crawl: 0, search: 0 });
    assert.deepEqual(proxyState, { active: 0, closed: 0 });
  }
});

test('gateway rejects a malformed native config with HTTP 200', async t => {
  const { request } = await gatewayFixture(t, { config: { results: [] } });
  const response = await request('/readyz');
  assert.equal(response.status, 503);
  const readiness = await response.json();
  assert.equal(readiness.core_ok, false);
  assert.equal(readiness.dependencies.find(item => item.name === 'searxng_config').error.kind, 'dependency_invalid_data');
});

test('gateway liveness is authenticated and does not evaluate dependencies', async t => {
  const { request, counts } = await gatewayFixture(t);
  assert.equal((await request('/healthz', false)).status, 401);
  assert.equal((await request('/readyz', false)).status, 401);
  for (let i = 0; i < 3; i++) assert.equal((await request('/healthz')).status, 200);
  assert.deepEqual(counts, { config: 0, crawler: 0, crawl: 0, search: 0 });
  const first = await (await request('/readyz')).json();
  const second = await (await request('/readyz')).json();
  assert.equal(first.checked_at, second.checked_at);
  assert.equal(first.core_ok, true);
  assert.equal(first.status, 'degraded');
  assert.deepEqual(counts, { config: 1, crawler: 1, crawl: 0, search: 0 });
});

test('default and explicit authenticated modes retain token validation and authorization', async t => {
  for (const flag of [undefined, '0']) {
    await t.test(flag === undefined ? 'unset' : flag, async t => {
      for (const value of [undefined, 'short']) {
        await t.test(value === undefined ? 'missing token' : 'short token', async t => {
          await assert.rejects(gatewayFixture(t, { env: { GATEWAY_ALLOW_ANONYMOUS: flag, GATEWAY_TOKEN: value } }), /GATEWAY_TOKEN must be at least 32 characters/);
        });
      }
      const { base, request, logs } = await gatewayFixture(t, { env: { GATEWAY_ALLOW_ANONYMOUS: flag } });
      assert.equal((await request('/readyz', false)).status, 401);
      const wrong = await fetch(`${base}/healthz`, { headers: { authorization: 'Bearer wrong' }, signal: AbortSignal.timeout(8000) });
      assert.equal(wrong.status, 401);
      assert.equal((await request('/healthz')).status, 200);
      assert.ok(!logs().includes('WITHOUT authentication'));
    });
  }
});

test('gateway rejects anonymous flag values other than unset, 0 or 1', async t => {
  for (const value of ['', 'true', '2']) {
    await t.test(JSON.stringify(value), async t => {
      await assert.rejects(gatewayFixture(t, { env: { GATEWAY_ALLOW_ANONYMOUS: value } }), /GATEWAY_ALLOW_ANONYMOUS must be unset, 0 or 1/);
    });
  }
});

test('anonymous gateway starts without a token and serves unauthenticated readiness', async t => {
  const { request } = await gatewayFixture(t, { env: { GATEWAY_ALLOW_ANONYMOUS: '1', GATEWAY_TOKEN: undefined } });
  const response = await request('/readyz', false);
  assert.equal(response.status, 503);
  const readiness = await response.json();
  assert.equal(readiness.core_ok, true);
  assert.equal(readiness.status, 'degraded');
});

test('anonymous gateway accepts empty and short tokens but rejects incorrect authorization', async t => {
  for (const value of [undefined, '', 'short', token]) {
    await t.test(value === undefined ? 'missing token' : value === '' ? 'empty token' : value === token ? 'valid token' : 'short token', async t => {
      const { base, request } = await gatewayFixture(t, { env: { GATEWAY_ALLOW_ANONYMOUS: '1', GATEWAY_TOKEN: value } });
      assert.equal((await request('/healthz', false)).status, 200);
      for (const authorization of ['Bearer wrong', 'Basic wrong', 'Bearer', '']) {
        const response = await fetch(`${base}/healthz`, { headers: { authorization }, signal: AbortSignal.timeout(8000) });
        assert.equal(response.status, 401, JSON.stringify(authorization));
        assert.deepEqual(await response.json(), { error: 'unauthorized' });
      }
      if (value) {
        const response = await fetch(`${base}/healthz`, { headers: { authorization: `Bearer ${value}` }, signal: AbortSignal.timeout(8000) });
        assert.equal(response.status, 200);
      }
    });
  }
});

test('anonymous gateway rate limits the client address even with changing forwarding or authorization headers', async t => {
  for (const value of [undefined, token]) {
    await t.test(value === undefined ? 'missing token' : 'configured token', async t => {
      const { base } = await gatewayFixture(t, { env: { GATEWAY_ALLOW_ANONYMOUS: '1', GATEWAY_TOKEN: value, GATEWAY_TOKEN_RATE_LIMIT: '2', GATEWAY_TOKEN_RATE_WINDOW_MS: '60000' } });
      const request = headers => fetch(`${base}/healthz`, { headers, signal: AbortSignal.timeout(8000) });
      assert.equal((await request({ authorization: 'Bearer wrong' })).status, 401);
      assert.equal((await request({ 'x-forwarded-for': '192.0.2.1' })).status, 200);
      assert.equal((await request({ 'x-forwarded-for': '192.0.2.2', ...(value ? { authorization: `Bearer ${value}` } : {}) })).status, 200);
      const response = await request({ 'x-forwarded-for': '192.0.2.3' });
      assert.equal(response.status, 429);
      assert.equal(response.headers.get('retry-after'), '60');
      assert.deepEqual(await response.json(), { error: 'rate limit exceeded', blocked_reason: 'token_rate_limit' });
      assert.equal((await request({ authorization: 'Bearer wrong' })).status, 401);
      const otherClientStatus = await new Promise((resolve, reject) => {
        http.get(`${base}/healthz`, { localAddress: '127.0.0.2', agent: false, timeout: 8000 }, response => {
          response.resume();
          response.once('end', () => resolve(response.statusCode));
        }).on('error', reject).on('timeout', function () { this.destroy(new Error('client request timed out')); });
      });
      assert.equal(otherClientStatus, 200, 'a different client address retains its own quota');
    });
  }
});

test('anonymous gateway emits exactly one prominent startup warning', async t => {
  const { request, logs } = await gatewayFixture(t, { env: { GATEWAY_ALLOW_ANONYMOUS: '1' } });
  await request('/healthz', false);
  await request('/healthz', false);
  const warnings = logs().split('\n').filter(line => line.includes('WITHOUT authentication'));
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /WARNING.*GATEWAY_ALLOW_ANONYMOUS=1/);
});

test('gateway rejects invalid readiness probe deadlines at startup', async t => {
  for (const value of ['', ' ', '0', '-1', '1.5', 'NaN', 'Infinity', 'invalid', '9007199254740992']) {
    await t.test(JSON.stringify(value), async t => {
      await assert.rejects(gatewayFixture(t, { env: { GATEWAY_PROBE_TIMEOUT_MS: value } }), /GATEWAY_PROBE_TIMEOUT_MS must be a positive safe integer/);
    });
  }
});

test('gateway default readiness deadline tolerates a slow config response', async t => {
  const { request } = await gatewayFixture(t, { configDelayMs: 8200, requestTimeoutMs: 15000 });
  const response = await request('/readyz');
  assert.equal(response.status, 503);
  const readiness = await response.json();
  const search = readiness.dependencies.find(item => item.name === 'searxng_config');
  assert.equal(search.ok, true);
  assert.equal(search.engines_count, 1);
  assert.ok(search.duration_ms >= 8200);
  assert.equal(readiness.core_ok, true);
});

test('gateway configurable readiness deadline still rejects slow SearXNG', async t => {
  const { request } = await gatewayFixture(t, { configDelayMs: 300, env: { GATEWAY_PROBE_TIMEOUT_MS: '80' } });
  const started = performance.now();
  const response = await request('/readyz');
  assert.equal(response.status, 503);
  const search = (await response.json()).dependencies.find(item => item.name === 'searxng_config');
  assert.equal(search.ok, false);
  assert.equal(search.error.kind, 'dependency_timeout');
  assert.ok(search.duration_ms >= 80);
  assert.ok(performance.now() - started < 1000);
});

test('gateway SearXNG probe succeeds within an explicitly raised deadline', async t => {
  const { request } = await gatewayFixture(t, { configDelayMs: 300, env: { GATEWAY_PROBE_TIMEOUT_MS: '1000' } });
  const search = (await (await request('/readyz')).json()).dependencies.find(item => item.name === 'searxng_config');
  assert.equal(search.ok, true);
  assert.equal(search.engines_count, 1);
});

test('gateway rejects live but uninitialized crawling', async t => {
  const { request } = await gatewayFixture(t, { crawler: { ok: false, initialized: false, lifecycle: 'starting' } });
  const readiness = await (await request('/readyz')).json();
  assert.equal(readiness.core_ok, false);
  assert.equal(readiness.status, 'failed');
  assert.equal(readiness.dependencies.find(item => item.name === 'crawl4ai').error.kind, 'crawler_uninitialized');
});

async function readinessFixture(t, options = {}) {
  let state = { config: validConfig, crawler: { ok: true, initialized: true, lifecycle: 'ready' }, ...options.state };
  const counts = { config: 0, crawler: 0, snapshot: 0, search: 0 };
  const sockets = new Set();
  const backend = http.createServer((req, res) => {
    const name = req.url === '/config' ? 'config' : req.url === '/readyz' ? 'crawler'
      : req.url === '/search' ? 'search' : 'unexpected';
    counts[name]++;
    if (name === 'config') options.onConfig?.(counts.snapshot);
    if (state[`${name}Hang`]) return;
    if (name === 'crawler') assert.equal(req.headers.authorization, `Bearer ${crawlToken}`);
    res.statusCode = state[`${name}Status`] ?? (name === 'unexpected' ? 405 : 200);
    if (state[`${name}Location`]) res.setHeader('location', state[`${name}Location`]);
    res.setHeader('content-type', 'application/json');
    if (name === 'config' && state.configTiming !== undefined) res.setHeader('server-timing', state.configTiming);
    if (state[`${name}Disconnect`]) return req.socket.destroy();
    res.end(state[`${name}Raw`] ?? JSON.stringify(state[name] ?? {}));
  });
  backend.on('connection', socket => { sockets.add(socket); socket.once('close', () => sockets.delete(socket)); });
  t.after(async () => { for (const socket of sockets) socket.destroy(); await new Promise(resolve => backend.close(resolve)); });
  const url = await listen(backend, options.listenOptions);
  const read = createReadiness({
    searxUrl: url, crawlUrl: url, crawlToken, secrets: [token, 'offline-extra-secret'],
    protectionState: { configured: options.protectionConfigured, snapshot: async () => {
      counts.snapshot++;
      if (state.snapshotError) throw state.snapshotError;
      if (state.snapshotHang) return new Promise(() => {});
      if (!(state.protectionEnabled ?? state.config?.outbound_protection?.enabled)) return { enabled: false };
      return { enabled: true, public_snapshot: state.evidence,
        descriptor: { ...identity, registry_digest: registryDigest } };
    } },
    ...options.config,
  });
  return { read, counts, set: change => { state = { ...state, ...change }; } };
}

test('readiness separates reviewed default capacity from observed responses without a search', async t => {
  const config = enginePoolConfig({ WAG_SEARCH_REVIEWED_ONLY: '1',
    WAG_SEARCH_ENGINE_POOL_GENERAL: 's1search,yandex,fynd', WAG_SEARCH_EXPLICIT_GENERAL: 'grokipedia' });
  const health = createEngineHealth(config);
  const inventory = ['s1search', 's1search', 'yandex', 'grokipedia'].map(name => ({ name, categories: ['general'] }));
  inventory.push({ name: 'fynd', enabled: false, categories: ['general'] },
    { name: 'fynd', enabled: true, categories: ['news'] });
  const { read, counts } = await readinessFixture(t, {
    state: { config: { ...validConfig, engines: inventory } },
    config: { cacheMs: 0, generalDefaultCount: engines => generalDefaultCount(engines, config, health) },
  });
  for (const [excluded, expected] of [[null, 2], ['yandex', 1], ['s1search', 0]]) {
    if (excluded) health.recordFailure(excluded, 'timeout');
    const result = await read();
    const [native, , search] = result.dependencies;
    assert.equal(native.general_default_count, expected);
    assert.equal(native.release_minimum_engines, 2);
    assert.equal(search.responsive_engine_count, undefined);
    assert.equal(result.public_connectivity_ok, false);
    assert.equal(result.core_ok, true);
    assert.equal(counts.search, 0);
    assert.ok(!JSON.stringify(result).includes('s1search'));
  }
  assert.equal(generalDefaultCount(inventory, enginePoolConfig({}), health), undefined);
});

test('readiness rejects malformed config, including a 200 error page', async t => {
  for (const config of [null, {}, { categories: 'invalid' }, { categories: {} },
    { categories: [], engines: null }, { categories: [null], engines: [] },
    { categories: ['general'], engines: [null, {}, { name: 42 }] }]) {
    const { read } = await readinessFixture(t, { state: { config } });
    const readiness = await read();
    assert.equal(readiness.core_ok, false);
    assert.equal(readiness.dependencies[0].error.kind, 'dependency_invalid_data');
  }
  const { read } = await readinessFixture(t, { state: { configRaw: '<html>not JSON</html>' } });
  assert.equal((await read()).dependencies[0].error.kind, 'dependency_invalid_data');
});

test('readiness rejects a config redirect without following it into search', async t => {
  const { read, counts } = await readinessFixture(t, { state: { configStatus: 302, configLocation: '/search' } });
  assert.equal((await read()).core_ok, false);
  assert.equal(counts.config, 1);
  assert.equal(counts.search, 0);
});

test('protected readiness waits for native admission before opening the same ledger', async t => {
  let snapshotsAtConfig;
  const evidence = { ...identity, age_s: 2, search: { status: 'passed' }, egress: { status: 'passed' } };
  const { read, counts } = await readinessFixture(t, { protectionConfigured: true,
    onConfig: snapshots => { snapshotsAtConfig = snapshots; }, state: { config: protectedConfig, evidence } });
  const result = await read();
  assert.equal(snapshotsAtConfig, 0);
  assert.equal(result.ok, true);
  assert.equal(counts.snapshot, 1);
  assert.equal(counts.search, 0);
});

test('a withheld native snapshot does not establish expiry or a failed search', async t => {
  const { read, counts } = await readinessFixture(t, { protectionConfigured: true, state: { config: protectedConfig } });
  const result = await read();
  assert.equal(result.core_ok, true);
  for (const item of result.dependencies.slice(2)) {
    assert.equal(item.lookup_reason, 'evidence_unknown');
    assert.equal(item.status, 'not_checked');
    assert.equal(item.public_unknown, true);
    assert.ok(!('reason' in item));
  }
  assert.equal(counts.search, 0);
});

test('a timed-out native config never starts a late snapshot', async t => {
  const { read, counts } = await readinessFixture(t, { protectionConfigured: true,
    config: { probeTimeoutMs: 100 }, state: { configHang: true } });
  const result = await read();
  assert.equal(result.core_ok, false);
  assert.equal(result.dependencies[0].error.kind, 'dependency_timeout');
  assert.equal(counts.snapshot, 0);
  assert.equal(counts.search, 0);
});

test('readiness maps existing evidence and drops cached passes at evidence expiry', async t => {
  let clock = 1000;
  let wall = Date.UTC(2026, 11, 16);
  const evidence = { ...identity, age_s: 59, search: { status: 'passed' }, egress: { status: 'passed' } };
  const { read, counts, set } = await readinessFixture(t, { state: { config: protectedConfig, evidence }, config: { now: () => clock, wallNow: () => wall } });
  const matched = await read();
  assert.equal(matched.checked_at, new Date(wall).toISOString());
  assert.equal(matched.ok, true);
  assert.equal(matched.status, 'passed');
  assert.ok(!JSON.stringify(matched).includes(identity.artifact_digest));
  assert.deepEqual(matched.dependencies.slice(2).map(({ status }) => status), ['passed', 'passed']);
  clock = 1999;
  assert.equal(await read(), matched);
  clock = 2000;
  wall -= 3600000;
  set({ evidence: { ...evidence, age_s: 60 } });
  const expired = await read();
  assert.equal(expired.checked_at, new Date(wall).toISOString());
  assert.equal(expired.core_ok, true);
  assert.equal(expired.dependencies[2].diagnostic, 'evidence_expired');
  assert.equal(expired.ok, false);
  assert.deepEqual(expired.dependencies.slice(2).map(({ status }) => status), ['unknown', 'unknown']);
  assert.ok(expired.dependencies.slice(2).every(item => item.lookup_reason === 'evidence_expired'));
  assert.ok(matched.dependencies.slice(2).every(item => !('lookup_reason' in item)));
  assert.equal(counts.snapshot, 2);
});

test('readiness retains known zero hits and drops counts once evidence expires', async t => {
  const evidence = { ...identity, age_s: 1, search: { status: 'degraded', reason: 'empty',
    result_count: 0, responsive_engine_count: 1 }, egress: { status: 'degraded', reason: 'connect_failed' } };
  const { read, set } = await readinessFixture(t, { config: { cacheMs: 0 }, state: { config: protectedConfig, evidence } });
  const result = await read();
  assert.equal(result.ok, false);
  const [, , search, egress] = result.dependencies;
  assert.equal(search.reason, 'empty');
  assert.equal(search.diagnostic, 'empty_with_responses');
  assert.ok(!('diagnostic' in egress));
  assert.equal(search.result_count, 0);
  assert.equal(search.responsive_engine_count, 1);
  assert.equal(egress.reason, 'connect_failed');
  set({ evidence: { ...evidence, age_s: 60 } });
  for (const dependency of (await read()).dependencies.slice(2)) {
    assert.equal(dependency.public_unknown, true);
    for (const key of ['result_count', 'responsive_engine_count', 'reason']) assert.ok(!(key in dependency));
  }
});

test('search diagnostics preserve failed gates and never start provider probes', async t => {
  const { read, set, counts } = await readinessFixture(t, { config: { cacheMs: 0 }, state: { config: protectedConfig } });
  assert.equal((await read()).dependencies[2].diagnostic, 'evidence_unknown');
  for (const [status, reason, result_count, responsive_engine_count, expected] of [
    ['degraded', 'empty', 0, 0, 'no_responsive_engines'],
    ['degraded', 'empty', 0, 2, 'empty_with_responses'],
    ['degraded', 'quality_failed', 3, 1, 'insufficient_responsive_engines'],
    ['degraded', 'quality_failed', 3, 2, 'quality_failed'],
    ['degraded', 'operation_failed', null, null, 'operation_failed'],
    ['refused', 'cooldown', null, null, 'refused'],
  ]) {
    set({ evidence: { ...identity, age_s: 1, search: { status, reason, result_count, responsive_engine_count },
      egress: { status: 'passed' } } });
    const result = await read();
    assert.equal(result.dependencies[2].diagnostic, expected);
    assert.equal(result.public_connectivity_ok, false);
    assert.equal(result.core_ok, true);
  }
  assert.equal(counts.search, 0);
});

test('readiness preserves the difference between refusal and unobserved egress', async t => {
  const { read } = await readinessFixture(t, { state: { config: protectedConfig, evidence: { ...identity, age_s: 1,
    search: { status: 'refused' }, egress: { status: 'not_checked' },
  } } });
  const readiness = await read();
  assert.equal(readiness.core_ok, true);
  assert.equal(readiness.status, 'degraded');
  assert.equal(readiness.dependencies[2].status, 'refused');
  assert.equal(readiness.dependencies[3].public_unknown, true);
});

test('core readiness fails on absent, disabled or mismatched native protection identity', async t => {
  const native = protectedConfig.outbound_protection;
  for (const descriptor of [undefined, { version: 2, contract: native.contract, enabled: false },
    { ...native, artifact_digest: 'd'.repeat(64) }, { ...native, config_digest: 'd'.repeat(64) },
    { ...native, registry_digest: 'd'.repeat(64) }]) {
    const { read, counts } = await readinessFixture(t, { protectionConfigured: true,
      state: { config: { ...protectedConfig, outbound_protection: descriptor }, protectionEnabled: true } });
    const readiness = await read();
    assert.equal(readiness.core_ok, false);
    assert.equal(readiness.dependencies[0].error.kind, 'protection_identity_mismatch');
    assert.equal(readiness.public_connectivity_ok, false);
    assert.equal(counts.search, 0);
  }
  const unavailable = await readinessFixture(t, { protectionConfigured: true,
    state: { snapshotError: new Error('unavailable'), config: protectedConfig } });
  assert.equal((await unavailable.read()).dependencies[0].error.kind, 'protection_unavailable');
});

test('invalid native descriptors fail core even with a busy ledger or fresh passes', async t => {
  for (const change of [{ extra: true }, { admission: 'invalid' }, { reason: undefined }, { reason: 'provenance_error' },
    { admission: 'blocked', reason: 'unsafe_interpreter' }, { admission: 'blocked' },
    { registry_digest: null }, { artifact_digest: ['a'.repeat(64)] }, { config_digest: 'invalid' }]) {
    const config = { ...protectedConfig, outbound_protection: { ...protectedConfig.outbound_protection, ...change } };
    const { read, set } = await readinessFixture(t, { config: { cacheMs: 0 }, state: { config,
      evidence: { ...identity, age_s: 1, search: { status: 'passed' }, egress: { status: 'passed' } } } });
    for (const snapshotError of [undefined, { reason: 'lock_busy' }]) {
      set({ snapshotError });
      const result = await read();
      assert.equal(result.core_ok, false);
      assert.equal(result.public_connectivity_ok, false);
      assert.equal(result.dependencies[0].error.kind, 'dependency_invalid_data');
    }
  }
});

test('native storage and provenance failures remain visible during snapshot contention', async t => {
  for (const reason of ['storage_error', 'schema_error', 'provenance_error', 'import_error']) {
    const config = { ...protectedConfig, outbound_protection: { ...protectedConfig.outbound_protection, admission: 'blocked', reason } };
    const { read } = await readinessFixture(t, { state: { config, snapshotError: { reason: 'lock_busy' } } });
    const result = await read();
    assert.equal(result.core_ok, false);
    assert.equal(result.public_connectivity_ok, false);
    assert.equal(result.dependencies[0].error.kind, 'protection_unavailable');
    assert.equal(result.dependencies[0].error.reason, reason);
  }
});

test('readiness rejects otherwise matching public evidence while admission is blocked', async t => {
  const { read } = await readinessFixture(t, { state: {
    config: { ...protectedConfig, outbound_protection: { ...protectedConfig.outbound_protection, admission: 'blocked', reason: 'operator_hold' } },
    evidence: { ...identity, age_s: 1, search: { status: 'passed' }, egress: { status: 'passed' } },
  } });
  const readiness = await read();
  assert.equal(readiness.core_ok, true);
  assert.equal(readiness.public_connectivity_ok, false);
  assert.ok(readiness.dependencies.slice(2).every(item => item.public_unknown));
});

test('a protected config needs a working adapter but a locked ledger leaves core healthy', async t => {
  const { read, set } = await readinessFixture(t, { state: { config: protectedConfig, protectionEnabled: false },
    config: { cacheMs: 0 },
  });
  const unavailable = await read();
  assert.equal(unavailable.core_ok, false);
  assert.equal(unavailable.dependencies[0].error.kind, 'protection_unavailable');
  set({ snapshotError: { reason: 'lock_busy' } });
  const busy = await read();
  assert.equal(busy.core_ok, true);
  assert.equal(busy.status, 'degraded');
  assert.ok(busy.dependencies.slice(2).every(item => item.public_unknown));
  assert.ok(busy.dependencies.slice(2).every(item => item.lookup_reason === 'lock_busy' && !('reason' in item)));
});

test('readiness reports a disconnected SearXNG as unhealthy within the configurable deadline', async t => {
  const { read } = await readinessFixture(t, { state: { configDisconnect: true }, config: { probeTimeoutMs: 500 } });
  const started = performance.now();
  const search = (await read()).dependencies[0];
  assert.equal(search.ok, false);
  assert.equal(search.error.kind, 'dependency_error');
  assert.ok(performance.now() - started < 1000);
});

test('readiness preserves sanitized backend diagnostics', async t => {
  const detail = `engine timeout ${token} ${crawlToken} offline-extra-secret https://user:password@engine.test/search?api_key=unknown#secret Authorization: Bearer unknown-header-secret`;
  const { read } = await readinessFixture(t, { state: { configStatus: 502, configRaw: detail, crawlerStatus: 503, crawlerRaw: '{"detail":"crawler starting"}' } });
  const readiness = await read();
  const serialized = JSON.stringify(readiness);
  for (const secret of [token, crawlToken, 'offline-extra-secret', 'user:password', 'api_key=unknown', 'unknown-header-secret']) assert.ok(!serialized.includes(secret), secret);
  assert.equal(readiness.dependencies[0].error.kind, 'dependency_http_status');
  assert.equal(readiness.dependencies[0].error.http_status, 502);
  assert.match(readiness.dependencies[0].error.message, /engine timeout/);
  assert.match(readiness.dependencies[1].error.message, /crawler starting/);

});

test('readiness coalesces stalled probes, caches bounded failures and recovers after expiry', async t => {
  let clock = 1000;
  const { read, counts, set } = await readinessFixture(t, { state: { configHang: true, crawlerHang: true, snapshotHang: true }, config: { now: () => clock, probeTimeoutMs: 80 } });
  const started = performance.now();
  const results = await Promise.all(Array.from({ length: 8 }, () => read()));
  assert.ok(performance.now() - started < 1000, 'parallel probes have one bounded deadline');
  assert.equal(results[0].status, 'failed');
  for (const dependency of results[0].dependencies.slice(0, 2)) assert.equal(dependency.error.kind, 'dependency_timeout');
  assert.equal(results[0].dependencies[3].public_unknown, true);
  assert.ok(results.every(result => result === results[0]));
  assert.deepEqual(counts, { config: 1, crawler: 1, snapshot: 1, search: 0 });
  set({ configHang: false, crawlerHang: false, snapshotHang: false });
  clock = 10999;
  assert.equal(await read(), results[0]);
  clock = 11000;
  const recovered = await read();
  assert.equal(recovered.core_ok, true);
  assert.equal(recovered.status, 'degraded');
  assert.deepEqual(counts, { config: 2, crawler: 2, snapshot: 2, search: 0 });
});

test('readiness never echoes quoted authorization or credential fields from backend errors', async t => {
  const { read } = await readinessFixture(t, { state: { configStatus: 401, configRaw: '{"detail":"backend auth failure","token":"unknown-json-secret","Authorization":"Basic unknown-basic-secret"}' } });
  const value = JSON.stringify(await read());
  assert.ok(!value.includes('unknown-json-secret'));
  assert.ok(!value.includes('unknown-basic-secret'));
  assert.match(value, /backend auth failure/);
});

test('readiness bounds oversized dependency responses and reports lookup failure as unknown', async t => {
  const oversized = await readinessFixture(t, { state: { configRaw: 'x'.repeat(262145) } });
  assert.equal((await oversized.read()).dependencies[0].error.kind, 'dependency_response_too_large');
  const network = await readinessFixture(t, { state: { snapshotError: new Error('unavailable sensitive detail') } });
  const readiness = await network.read();
  assert.equal(readiness.status, 'degraded');
  assert.ok(readiness.dependencies.slice(2).every(item => item.status === 'unknown' && item.public_unknown));
  assert.ok(!JSON.stringify(readiness).includes('sensitive detail'));
});
