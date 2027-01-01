import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { chmod, copyFile, mkdir, mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { DEFAULT_PROBE_TIMEOUT_MS } from './readiness.mjs';

const scripts = path.resolve(import.meta.dirname, '../scripts');
const bash = process.env.BASH_PATH ?? (process.platform === 'win32' ? path.join(process.env.ProgramFiles, 'Git/bin/bash.exe') : 'bash');
const gatewayToken = 'offline-shell-gateway-secret-'.repeat(2);
const crawlerToken = 'offline-shell-crawler-secret-'.repeat(2);
const posix = value => value.replaceAll('\\', '/').replace(/^([a-z]):/i, (_, drive) => `/${drive.toLowerCase()}`);

function readinessBody(mode = 'healthy') {
  const crawler = { name: 'crawl4ai', scope: 'core', ok: true };
  const search = { name: 'searxng_search', scope: 'public_connectivity', ok: true, status: 'passed',
    result_count: 3, responsive_engine_count: 2 };
  const body = { ok: true, core_ok: true, public_connectivity_ok: true, status: 'passed', dependencies: [
    { name: 'searxng_config', scope: 'core', ok: true }, crawler,
    search, { name: 'egress_proxy', scope: 'public_connectivity', ok: true, status: 'passed' },
  ] };
  if (mode === 'core') {
    Object.assign(body, { ok: false, core_ok: false, status: 'failed' });
    Object.assign(crawler, { ok: false, error: { kind: 'crawler_uninitialized', message: 'crawler starting' } });
  }
  if (['public', 'zero-hit', 'expired', 'expired-counts', 'expired-reason'].includes(mode)) {
    Object.assign(body.dependencies[0], { general_default_count: 1, release_minimum_engines: 2 });
    Object.assign(body, { ok: false, public_connectivity_ok: false, status: 'degraded' });
    Object.assign(search, mode === 'zero-hit'
      ? { ok: false, status: 'degraded', reason: 'empty', result_count: 0, responsive_engine_count: 1 }
      : { ok: false, status: 'unknown', public_unknown: true });
  }
  if (mode.startsWith('expired')) {
    for (const dependency of body.dependencies.slice(2)) {
      Object.assign(dependency, { ok: false, public_unknown: true, status: 'unknown', lookup_reason: 'evidence_expired' });
    }
    if (mode !== 'expired-counts') {
      delete search.result_count;
      delete search.responsive_engine_count;
    }
    if (mode === 'expired-reason') search.reason = 'empty';
  }
  if (mode === 'passed-lookup') search.lookup_reason = 'lock_busy';
  if (mode === 'egress-counts') body.dependencies[3].result_count = 3;
  if (mode === 'bad-status') body.status = 'failed';
  if (mode === 'missing-status') delete body.status;
  if (mode === 'missing-egress') body.dependencies.pop();
  if (mode === 'duplicate') body.dependencies[3] = search;
  if (mode === 'no-evidence') body.dependencies = [];
  if (mode === 'bad-core') crawler.ok = false;
  if (mode === 'bad-public') Object.assign(search, { ok: false, status: 'unknown', public_unknown: true });
  if (mode === 'bad-pass') search.status = 'refused';
  if (mode === 'zero-pass') search.result_count = 0;
  if (mode === 'single-pass') search.responsive_engine_count = 1;
  if (mode === 'failed-pass') search.reason = 'empty';
  if (mode === 'missing-public-status') delete search.status;
  return body;
}

async function fixture(t, { gatewayEnv, realGateway = false, search = {} } = {}) {
  const root = await mkdtemp(path.join(os.tmpdir(), 'wag-shell-health-'));
  await Promise.all(['scripts', 'bin', 'secrets'].map(name => mkdir(path.join(root, name))));
  // Exercise the old script too during the initial red cycle.
  const source = (await readFile(path.join(scripts, 'healthcheck.sh'), 'utf8')).replace('ROOT=/data/web-access-gateway', `ROOT="${posix(root)}"`);
  await writeFile(path.join(root, 'scripts/healthcheck.sh'), source);
  await copyFile(path.join(scripts, 'healthcheck-diagnostics.py'), path.join(root, 'scripts/healthcheck-diagnostics.py')).catch(error => { if (error.code !== 'ENOENT') throw error; });
  await writeFile(path.join(root, 'secrets/gateway.env'), gatewayEnv ?? `GATEWAY_HOST=fixture.test\nGATEWAY_PORT=8930\nGATEWAY_TOKEN=${gatewayToken}\nCRAWL4AI_TOKEN=${crawlerToken}\nOTHER_API_KEY=offline-other-secret\n`);
  await writeFile(path.join(root, 'bin/systemctl'), `#!/usr/bin/env bash
if [[ "$FIXTURE_MODE" == hang ]]; then exec sleep 30; fi
if [[ "$1" == show ]]; then printf '0\\n'; exit 0; fi
[[ "$1" == is-active && "$2" == --quiet ]] || exit 1
shift 2
# Like systemctl, succeed when any requested unit is active.
for unit; do [[ "$unit" == "$FIXTURE_MODE" ]] || exit 0; done
exit 3
`);
  await writeFile(path.join(root, 'bin/timeout'), `#!/usr/bin/env bash
if [[ "$1" == --foreground ]]; then printf '%s\\n' "$4" >> "$WAG_ROOT/request-wrappers"; fi
exec /usr/bin/timeout "$@"
`);
  await writeFile(path.join(root, 'bin/curl'), `#!/usr/bin/env bash
original=("$@")
output=''; headers=''; writeout=false; url=''; max_time=''
while (($#)); do
  case "$1" in --output) output="$2"; shift;; --dump-header) headers="$2"; shift;; --write-out) writeout=true; shift;; --max-time) max_time="$2"; shift;; -H|--proxy) shift;; http*) url="$1";; esac
  shift
done
printf '%s %s\\n' "$max_time" "$url" >> "$WAG_ROOT/request-deadlines"
if [[ "$FIXTURE_MODE" == dependencies-late ]]; then
  case "$url" in
    *:11235/healthz)
      if mkdir "$WAG_ROOT/seen-\${url##*/}"; then exit 7; fi ;;
  esac
fi
if [[ "$FIXTURE_MODE" == ready-connect-error && "$url" == */readyz ]]; then exit 7; fi
if [[ "$FIXTURE_MODE" == slow-health && "$url" == *":$GATEWAY_PORT/healthz" ]]; then sleep 3; fi
if [[ "$FIXTURE_MODE" == gateway-connect-late && "$url" == *":$GATEWAY_PORT/healthz" ]]; then
  attempts=0
  [[ -f "$WAG_ROOT/gateway-attempts" ]] && attempts=$(cat "$WAG_ROOT/gateway-attempts")
  attempts=$((attempts + 1))
  printf '%s' "$attempts" > "$WAG_ROOT/gateway-attempts"
  if ((attempts < 3)); then printf 'curl: (7) gateway listener is still starting\n' >&2; exit 7; fi
fi
if [[ "$FIXTURE_REAL_GATEWAY" == 1 && "$url" == *":$GATEWAY_PORT/"* ]]; then
  exec "$FIXTURE_REAL_CURL" --noproxy '*' "\${original[@]}"
fi
status=200
body='{"ok":true,"status":"ok"}'
case "$url" in
  */mcp) status=405; body='{}';;
  */readyz)
    body="$FIXTURE_READY_BODY"
    case "$FIXTURE_MODE" in
      public|core|zero-hit|expired*) status=503;;
      malformed) body='<html>invalid readiness</html>';;
    esac;;
  */search*) body='{"results":[{"url":"https://example.com/","title":"Example","content":"Example"}]}'
    if [[ "$FIXTURE_MODE" == empty ]]; then body='{"results":[],"unresponsive_engines":[["bing","timeout"]]}'; fi
    if [[ -n "$FIXTURE_SEARCH_BODY" ]]; then body="$FIXTURE_SEARCH_BODY"; fi
    status="$FIXTURE_SEARCH_STATUS"
    if [[ "$FIXTURE_SEARCH_CODE" != 0 ]]; then printf 'curl: search connection failed\\n' >&2; exit "$FIXTURE_SEARCH_CODE"; fi;;
esac
if [[ "$FIXTURE_MODE" == curl-timeout && "$url" == */healthz ]]; then
  printf 'curl: (28) timeout %s %s offline-other-secret https://user:password@engine.test/?token=unknown-token Authorization: Bearer unknown-header-secret\\n' "$GATEWAY_TOKEN" "$CRAWL4AI_TOKEN" >&2
  exit 28
fi
if [[ "$FIXTURE_MODE" == http-error && "$url" == */healthz ]]; then status=503; body='{"detail":"backend init failed","token":"unknown-json-secret","Authorization":"Basic unknown-basic-secret"}'; fi
if [[ "$FIXTURE_MODE" == curl-6 && "$url" == */healthz ]]; then printf 'curl: DNS resolution failed\\n' >&2; exit 6; fi
if [[ "$FIXTURE_MODE" == curl-60 && "$url" == */healthz ]]; then printf 'curl: TLS certificate verification failed\\n' >&2; exit 60; fi
if [[ -n "$headers" ]]; then
  printf 'HTTP/1.1 %s Fixture\\r\\n' "$status" > "$headers"
  if [[ "$url" == */search* ]]; then printf '%s\\r\\n' "$FIXTURE_SEARCH_HEADERS" >> "$headers"; fi
  printf '\\r\\n' >> "$headers"
fi
if [[ -n "$output" ]]; then printf '%s' "$body" > "$output"; else printf '%s' "$body"; fi
if [[ "$writeout" == true ]]; then printf '%s' "$status"; fi
`);
  await writeFile(path.join(root, 'shell-env'), `export PATH="${posix(root)}/bin:$PATH"\n`);
  await Promise.all(['curl', 'systemctl', 'timeout'].map(name => chmod(path.join(root, 'bin', name), 0o755)));
  t.after(() => rm(root, { recursive: true, force: true }));
  return async (mode, args = [], extra = {}) => {
    await Promise.all(['request-deadlines', 'request-wrappers'].map(name => writeFile(path.join(root, name), '')));
    const environment = { ...process.env };
    delete environment.MSYS_NO_PATHCONV;
    delete environment.MSYS2_ARG_CONV_EXCL;
    const child = spawn(bash, [...(extra.trace ? ['-x'] : []), posix(path.join(root, 'scripts/healthcheck.sh')), ...args], {
      env: { ...environment, PATH: `${path.join(root, 'bin')}${path.delimiter}${process.env.PATH}`, WAG_ROOT: posix(root), TMPDIR: posix(root), BASH_ENV: posix(path.join(root, 'shell-env')), FIXTURE_MODE: mode, FIXTURE_READY_BODY: JSON.stringify(readinessBody(mode)), FIXTURE_SEARCH_BODY: typeof search.body === 'string' ? search.body : search.body === undefined ? '' : JSON.stringify(search.body), FIXTURE_SEARCH_STATUS: String(search.status ?? 200), FIXTURE_SEARCH_CODE: String(search.code ?? 0), FIXTURE_SEARCH_HEADERS: search.headers ?? `Server-Timing: ${search.timing ?? ''}`, FIXTURE_REAL_GATEWAY: realGateway ? '1' : '0', FIXTURE_REAL_CURL: process.platform === 'win32' ? posix(path.join(process.env.SystemRoot, 'System32/curl.exe')) : '/usr/bin/curl', WAG_HEALTHCHECK_TIMEOUT_SECONDS: extra.deadline ?? '45' }, stdio: ['ignore', 'pipe', 'pipe'],
    });
    let stdout = ''; let stderr = '';
    child.stdout.on('data', chunk => { stdout += chunk; });
    child.stderr.on('data', chunk => { stderr += chunk; });
    const guard = setTimeout(() => child.kill(), 20000);
    const result = await new Promise((resolve, reject) => { child.once('error', reject); child.once('exit', (code, signal) => resolve({ code, signal })); });
    clearTimeout(guard);
    assert.ok(!(await readdir(root)).some(name => name.startsWith('tmp.')), 'healthcheck removes captured diagnostic files on all terminal paths');
    const requests = (await readFile(path.join(root, 'request-deadlines'), 'utf8').catch(() => '')).trim().split(/\r?\n/).filter(Boolean).map(line => {
      const [seconds, url] = line.split(' ');
      return { seconds: Number(seconds), url };
    });
    const wrappers = (await readFile(path.join(root, 'request-wrappers'), 'utf8').catch(() => '')).trim().split(/\r?\n/).filter(Boolean);
    const gatewayAttempts = Number(await readFile(path.join(root, 'gateway-attempts'), 'utf8').catch(() => '0'));
    return { ...result, stdout, stderr, requests, wrappers, gatewayAttempts, lines: (stdout + stderr).split(/\r?\n/).filter(line => line.startsWith('{')).map(line => JSON.parse(line)) };
  };
}

test('shell probes the local bind independently of the default logical Host, including wildcards and overrides', async t => {
  const template = (await readFile(path.resolve(scripts, '../config/gateway.env.template'), 'utf8')).replaceAll('\r\n', '\n');
  for (const [bind, listenHost, override] of [
    ['127.0.0.1', '127.0.0.1'], ['0.0.0.0', '127.0.0.1'],
    ['::1', '::1'], ['::', '::1'], ['[::1]', '::1'],
    ['not-a-local-listener.fixture.test', '127.0.0.1', '127.0.0.1'],
  ]) {
    await t.test(`${bind}${override ? ' with explicit probe override' : ''}`, async t => {
      const seen = [];
      const server = http.createServer((req, res) => {
        seen.push({ path: req.url, host: req.headers.host });
        res.setHeader('content-type', 'application/json');
        if (req.headers.host !== `yosef-server:${server.address().port}`) { res.writeHead(403); res.end('{}'); return; }
        res.end(JSON.stringify(readinessBody()));
      });
      await new Promise((resolve, reject) => { server.once('error', reject); server.listen(0, listenHost, resolve); });
      t.after(() => new Promise(resolve => { server.closeAllConnections(); server.close(resolve); }));
      const port = server.address().port;
      const gatewayEnv = template.replace(/^GATEWAY_PORT=.*$/m, `GATEWAY_PORT=${port}`)
        .replace(/^GATEWAY_BIND_HOST=.*$/m, `GATEWAY_BIND_HOST=${bind}`)
        .replace(/^GATEWAY_TOKEN=.*$/m, `GATEWAY_TOKEN=${gatewayToken}`) +
        (override ? `\nGATEWAY_HEALTHCHECK_HOST=${override}\n` : '\n');
      const run = await fixture(t, { gatewayEnv, realGateway: true });
      const result = await run('healthy', ['--core-only']);
      assert.equal(result.code, 0, JSON.stringify(result));
      assert.deepEqual(seen, [{ path: '/healthz', host: `yosef-server:${port}` }, { path: '/readyz', host: `yosef-server:${port}` }]);
    });
  }
});

async function delayedGateway(t, { delayMs, probeMs } = {}) {
  const timers = new Set();
  const server = http.createServer((req, res) => {
    const respond = () => res.end(JSON.stringify(readinessBody()));
    if (req.url !== '/readyz') { respond(); return; }
    if (delayMs === undefined) return;
    const timer = setTimeout(() => { timers.delete(timer); respond(); }, delayMs);
    timers.add(timer);
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => {
    for (const timer of timers) clearTimeout(timer);
    return new Promise(resolve => { server.closeAllConnections(); server.close(resolve); });
  });
  return fixture(t, {
    realGateway: true,
    gatewayEnv: `GATEWAY_HOST=fixture.test\nGATEWAY_PORT=${server.address().port}\nGATEWAY_TOKEN=${gatewayToken}\n${probeMs === undefined ? '' : `GATEWAY_PROBE_TIMEOUT_MS=${probeMs}\n`}`,
  });
}

test('shell full healthcheck accepts readiness slower than the old eight-second client deadline', async t => {
  const run = await delayedGateway(t, { delayMs: 8250 });
  const result = await run('healthy');
  assert.equal(result.code, 0, JSON.stringify(result));
  assert.equal(result.lines.find(line => line.layer === 'gateway-ready').ok, true);
  assert.equal(result.requests.find(request => request.url.endsWith('/readyz')).seconds, Math.ceil(DEFAULT_PROBE_TIMEOUT_MS / 1000) + 2);
  assert.ok(result.wrappers.includes('13s'));
  assert.ok(result.requests.filter(request => !request.url.endsWith('/readyz')).every(request => request.seconds === 8));
});

test('shell couples readiness curl and wrapper deadlines to the configured gateway budget', async t => {
  const run = await delayedGateway(t, { delayMs: 1100, probeMs: 1500 });
  const result = await run('healthy');
  assert.equal(result.code, 0, JSON.stringify(result));
  assert.equal(result.requests.find(request => request.url.endsWith('/readyz')).seconds, 4);
  assert.ok(result.wrappers.includes('5s'));
});

test('shell readiness beyond its client budget or never answering remains a curl timeout', async t => {
  for (const delayMs of [4500, undefined]) {
    await t.test(delayMs === undefined ? 'never answers' : 'beyond budget', async t => {
      const run = await delayedGateway(t, { delayMs, probeMs: 100 });
      const started = performance.now();
      const result = await run('healthy');
      assert.equal(result.code, 1, JSON.stringify(result));
      const readiness = result.lines.find(line => line.layer === 'gateway-ready');
      assert.equal(readiness.exit_code, 28);
      assert.equal(readiness.error.kind, 'curl_timeout');
      assert.equal(result.requests.find(request => request.url.endsWith('/readyz')).seconds, 3);
      assert.ok(result.wrappers.includes('4s'));
      assert.ok(performance.now() - started < 7000, 'request must expire without waiting for the overall guard');
    });
  }
});

test('shell rejects each inactive service even when all peers are active', async t => {
  for (const service of ['egress-proxy', 'crawl4ai', 'gateway']) {
    const unit = 'web-access-' + service + '.service';
    const run = await fixture(t);
    const result = await run(unit, service === 'gateway' ? [] : ['--core-only']);
    assert.equal(result.code, 1, unit);
    assert.equal(result.requests.length, 0);
    assert.equal(result.lines.length, 1);
    const [failure] = result.lines;
    assert.equal(failure.layer, 'process');
    assert.equal(failure.exit_code, 3);
    assert.ok(failure.error.message.includes(unit));
  }
});

test('shell core-only still gates promptly without additional public checks or waits', async t => {
  const run = await delayedGateway(t, { delayMs: 0 });
  const started = performance.now();
  const result = await run('healthy', ['--core-only']);
  assert.equal(result.code, 0, JSON.stringify(result));
  assert.deepEqual(result.lines.map(line => line.layer), ['process', 'gateway', 'crawl4ai', 'gateway-ready']);
  assert.equal(result.requests.length, 3);
  assert.equal(result.requests.find(request => request.url.endsWith('/readyz')).seconds, Math.ceil(DEFAULT_PROBE_TIMEOUT_MS / 1000) + 2);
  assert.ok(performance.now() - started < 5000, 'core-only must return as soon as readiness answers');
});

test('shell retries only a local gateway connection while the listener starts', async t => {
  const run = await fixture(t);
  const result = await run('gateway-connect-late', ['--core-only']);
  assert.equal(result.code, 0, JSON.stringify(result));
  assert.equal(result.gatewayAttempts, 3);
  assert.deepEqual(result.lines.map(line => line.layer), ['process', 'gateway', 'crawl4ai', 'gateway-ready']);
  assert.equal(result.requests.filter(({ url }) => url.includes('/readyz')).length, 1);
  assert.ok(!result.requests.some(({ url }) => url.includes('/search') || url.includes('example.com')));
});

test('core startup tolerates late crawler listeners without repeating readiness', async t => {
  const run = await fixture(t);
  const result = await run('dependencies-late', ['--core-only']);
  assert.equal(result.code, 0, JSON.stringify(result));
  assert.deepEqual(result.requests.map(({ url }) => new URL(url).port), ['8930', '11235', '11235', '8930']);
  assert.equal(result.requests.filter(({ url }) => url.endsWith('/readyz')).length, 1);
});

test('readiness connection refusal is terminal even during startup', async t => {
  const run = await fixture(t);
  const result = await run('ready-connect-error', ['--core-only']);
  assert.equal(result.code, 1, JSON.stringify(result));
  assert.equal(result.requests.filter(({ url }) => url.endsWith('/readyz')).length, 1);
});

test('shell rejects readiness deadlines that cannot fit the actual overall budget', async t => {
  const run = await fixture(t, { gatewayEnv: `GATEWAY_PORT=8930\nGATEWAY_TOKEN=${gatewayToken}\nWAG_HEALTHCHECK_TIMEOUT_SECONDS=60\n` });
  const result = await run('healthy', [], { deadline: '8' });
  assert.equal(result.code, 1, JSON.stringify(result));
  assert.equal(result.lines.find(line => line.layer === 'gateway-ready').error.kind, 'invalid_deadline');
  assert.ok(!result.requests.some(request => request.url.endsWith('/readyz')));
  assert.ok(result.requests.every(request => request.seconds < 8));
});

test('shell reserves elapsed time from preceding layers before requesting readiness', async t => {
  const run = await fixture(t);
  const result = await run('slow-health', ['--core-only'], { deadline: '17' });
  assert.equal(result.code, 1, JSON.stringify(result));
  assert.equal(result.lines.find(line => line.layer === 'gateway-ready').error.kind, 'invalid_deadline');
  assert.ok(!result.requests.some(request => request.url.endsWith('/readyz')));
});

test('shell keeps gateway numeric config syntax and normalizes decimal overall budgets', async t => {
  for (const probeMs of ['1e4', '10000.0', '00000000000000010000', '0x2710']) {
    await t.test(probeMs, async t => {
      const run = await fixture(t, { gatewayEnv: `GATEWAY_PORT=8930\nGATEWAY_TOKEN=${gatewayToken}\nGATEWAY_PROBE_TIMEOUT_MS=${probeMs}\n` });
      const result = await run('healthy', ['--core-only'], { deadline: '045' });
      assert.equal(result.code, 0, JSON.stringify(result));
      assert.equal(result.requests.find(request => request.url.endsWith('/readyz')).seconds, 12);
    });
  }
  const large = await fixture(t, { gatewayEnv: `GATEWAY_PORT=8930\nGATEWAY_TOKEN=${gatewayToken}\nGATEWAY_PROBE_TIMEOUT_MS=35000\n` });
  const decimal = await large('healthy', ['--core-only'], { deadline: '045' });
  assert.equal(decimal.code, 0, JSON.stringify(decimal));
  assert.equal(decimal.requests.find(request => request.url.endsWith('/readyz')).seconds, 37);
  const run = await fixture(t);
  const short = await run('healthy', [], { deadline: '08' });
  assert.equal(short.code, 1, JSON.stringify(short));
  assert.equal(short.lines.find(line => line.layer === 'gateway-ready').error.kind, 'invalid_deadline');
  for (const deadline of ['0', '61', '9999999999999999999999999999', 'invalid']) {
    const result = await run('healthy', [], { deadline });
    assert.equal(result.code, 1, JSON.stringify(result));
    assert.equal(result.lines.find(line => line.layer === 'healthcheck').error.kind, 'invalid_deadline');
  }
});

test('shell rejects invalid or oversized readiness budgets with structured diagnostics', async t => {
  for (const probeMs of ['', '0', '-1', '1.5', 'NaN', '1_000', '9007199254740992', '9007199254740991']) {
    await t.test(probeMs || 'empty', async t => {
      const run = await fixture(t, { gatewayEnv: `GATEWAY_PORT=8930\nGATEWAY_TOKEN=${gatewayToken}\nGATEWAY_PROBE_TIMEOUT_MS=${probeMs}\n` });
      const result = await run('healthy', ['--core-only']);
      assert.equal(result.code, 1, JSON.stringify(result));
      assert.equal(result.lines.find(line => line.layer === 'gateway-ready').error.kind, 'invalid_deadline');
      assert.ok(!result.requests.some(request => request.url.endsWith('/readyz')));
    });
  }
});

test('shell core-only rejects an uninitialized crawler rather than merely live processes', async t => {
  const run = await fixture(t);
  const result = await run('core', ['--core-only']);
  assert.equal(result.code, 1, JSON.stringify(result));
  assert.ok(result.lines.some(line => JSON.stringify(line).includes('crawler_uninitialized')), JSON.stringify(result));
});

test('shell preserves healthy core versus degraded public deployment outcomes', async t => {
  const run = await fixture(t);
  assert.equal((await run('healthy', ['--core-only'])).code, 0);
  assert.equal((await run('healthy')).code, 0);
  const core = await run('public', ['--core-only']);
  assert.equal(core.code, 0, core.stderr);
  assert.equal(core.lines.find(line => line.layer === 'gateway-ready').public_connectivity_ok, false);
  const config = core.lines.find(line => line.layer === 'gateway-ready').dependencies[0];
  assert.equal(config.general_default_count, 1);
  assert.equal(config.release_minimum_engines, 2);
  const full = await run('public');
  assert.equal(full.code, 1);
  assert.equal(full.lines.find(line => line.layer === 'gateway-ready').error.kind, 'public_connectivity');
});

test('shell rejects contradictory readiness and retains real zero-hit diagnostics', async t => {
  const run = await fixture(t);
  for (const mode of ['bad-status', 'bad-core', 'bad-public', 'bad-pass', 'missing-status', 'missing-egress',
    'duplicate', 'no-evidence', 'zero-pass', 'single-pass', 'failed-pass', 'missing-public-status',
    'expired-counts', 'expired-reason', 'passed-lookup', 'egress-counts']) {
    const result = await run(mode, mode === 'bad-public' ? [] : ['--core-only']);
    assert.equal(result.code, 1);
    assert.equal(result.lines.find(line => line.layer === 'gateway-ready').error.kind, 'dependency_invalid_data');
  }
  const result = await run('zero-hit', ['--core-only']);
  assert.equal(result.code, 0);
  const search = result.lines.find(line => line.layer === 'gateway-ready').dependencies.find(item => item.name === 'searxng_search');
  assert.equal(search.reason, 'empty');
  assert.equal(search.result_count, 0);
  assert.equal(search.responsive_engine_count, 1);
  for (const args of [[], ['--core-only']]) {
    const expired = await run('expired', args);
    assert.equal(expired.code, args.length ? 0 : 1);
    const ready = expired.lines.find(line => line.layer === 'gateway-ready');
    assert.equal(ready.core_ok, true);
    assert.equal(ready.public_connectivity_ok, false);
    assert.deepEqual(ready.dependencies.slice(2).map(item => item.lookup_reason), ['evidence_expired', 'evidence_expired']);
  }
});

test('shell full and core healthchecks consume readiness without direct public requests', async t => {
  const run = await fixture(t);
  for (const [mode, args, exit] of [
    ['healthy', [], 0], ['public', [], 1], ['public', ['--core-only'], 0],
  ]) {
    for (let repeat = 0; repeat < 2; repeat++) {
      const result = await run(mode, args);
      assert.equal(result.code, exit, JSON.stringify(result));
      assert.equal(result.requests.filter(({ url }) => url.endsWith('/readyz')).length, 1);
      assert.ok(!result.requests.some(({ url }) => url.includes('/search') || url.includes('example.com')));
    }
  }
});

test('shell preserves curl categories and redacts diagnostics even under inherited tracing', async t => {
  const run = await fixture(t);
  const result = await run('curl-timeout', ['--core-only'], { trace: true });
  assert.equal(result.code, 1);
  const gateway = result.lines.find(line => line.layer === 'gateway');
  assert.equal(gateway.exit_code, 28);
  assert.equal(gateway.error.kind, 'curl_timeout');
  assert.match(gateway.error.message, /timeout/);
  for (const secret of [gatewayToken, crawlerToken, 'offline-other-secret', 'user:password', 'unknown-token', 'unknown-header-secret']) assert.ok(!(result.stdout + result.stderr).includes(secret), secret);
  const backend = await run('http-error');
  const backendDiagnostic = backend.lines.find(line => line.layer === 'gateway');
  assert.equal(backendDiagnostic.http_status, 503);
  assert.equal(backendDiagnostic.error.kind, 'dependency_http_status');
  assert.match(backendDiagnostic.error.message, /backend init failed/);
  assert.ok(!(backend.stdout + backend.stderr).includes('unknown-json-secret'));
  assert.ok(!(backend.stdout + backend.stderr).includes('unknown-basic-secret'));
  for (const [mode, kind] of [['curl-6', 'curl_dns'], ['curl-60', 'curl_tls']]) {
    const response = await run(mode);
    assert.equal(response.lines.find(line => line.layer === 'gateway').error.kind, kind);
  }
});

test('shell fails safely on malformed readiness and bounds a hung command overall', async t => {
  const run = await fixture(t);
  const invalid = await run('malformed', ['--core-only']);
  assert.equal(invalid.code, 1);
  assert.equal(invalid.lines.find(line => line.layer === 'gateway-ready').error.kind, 'dependency_invalid_data');
  const started = performance.now();
  const hung = await run('hang', ['--core-only'], { deadline: '2' });
  assert.equal(hung.code, 124, JSON.stringify(hung));
  assert.ok(performance.now() - started < 6000, 'healthcheck must exit itself, not rely on the external test guard');
  assert.equal(hung.lines.find(line => line.layer === 'healthcheck').error.kind, 'healthcheck_timeout');
});
