import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { capture } from './spec82-gateway-capture.mjs';

const python = process.platform === 'win32' ? 'python' : 'python3';
const script = fileURLToPath(new URL('../scripts/spec82-gateway-benchmark.py', import.meta.url));
const raw = execFileSync(python, ['-B', script, '--plan']);
const queries = JSON.parse(raw).queries;
const token = 'fixture-only'.repeat(4);
const currentPlan = fileURLToPath(new URL('../eval/spec82-current-strict-v1.json', import.meta.url));
function fixture(t, status = 200) {
  const dir = mkdtempSync(join(tmpdir(), 'wag82-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const plan = join(dir, 'plan.json');
  writeFileSync(plan, raw);
  const calls = [];
  async function send(url, init) {
    calls.push([url.href, init.redirect, init.method]);
    if (init.method === 'GET') return new Response(null, { status: 405 });
    if (init.method === 'DELETE') return new Response(null, { status: 204 });
    const { id, method, params } = JSON.parse(init.body);
    const reply = result => Response.json({ jsonrpc: '2.0', id, result }, { headers: { 'mcp-session-id': 'fixture' } });
    if (method === 'initialize') return reply({ protocolVersion: params.protocolVersion,
      capabilities: { tools: {} }, serverInfo: { name: 'fixture', version: '1' } });
    if (method === 'notifications/initialized') return new Response(null, { status: 202 });
    if (method !== 'tools/call' || params.name !== 'web_search') throw new Error();
    if (typeof status === 'number' && status !== 200) return new Response(token, { status, headers: { location: 'https://invalid.example/' } });
    const protection = { version: 2, enabled: true, contract: 'wag.outbound.v2', status: 'complete',
      artifact_digest: 'a'.repeat(64), registry_digest: 'b'.repeat(64), config_digest: 'c'.repeat(64),
      retryable: true, engines: [] };
    const bingCooldown = { engine: 'bing', category: 'general', status: 'refused', reason: 'cooldown', outcome: null,
      reservations: 0, connection_attempts: 0, http_attempts: 0, result_count: 0, elapsed_s: null,
      deadline_exceeded: false };
    const yandexSuccess = { engine: 'yandex', category: 'general', status: 'admitted', reason: null, outcome: 'ok',
      reservations: 1, connection_attempts: 1, http_attempts: 1, result_count: 15, elapsed_s: 0.2,
      deadline_exceeded: false };
    const yandexError = { ...yandexSuccess, outcome: 'runtime_error', result_count: 0 };
    const partialProtection = status => ({ ...protection, status: 'partial', retryable: false,
      engines: status === 'bing-cooldown' ? [yandexSuccess, bingCooldown]
        : status === 'bing-cooldown-and-error' ? [yandexError, bingCooldown] : [] });
    const structuredContent = {
      query: params.arguments.query,
      results: status === 'bing-cooldown' ? [{ url: 'https://result.example/item' }] : [],
      retryable: !['partial', 'bing-cooldown', 'bing-cooldown-and-error'].includes(status),
      ...(params.arguments.time_window_strict ? {
        time_range: 'day', time_window_strict: true, time_range_applied: true, evidence_policy: 'spec82_page_only',
        news_verification: { window: 'calendar_today', evaluated_at: new Date().toISOString() },
        results: status === 'leak' ? [{ url: 'https://publisher.example/a' }] : [],
      } : {}),
      ...(typeof status === 'object' ? { provider_attempts: [status] } : {}),
      ...(['degraded', 'bing-cooldown', 'bing-cooldown-and-error'].includes(status) ? { degraded: true } : {}),
      ...(status === 'masked' ? { failure_classes: {}, unresponsive_engines: [['bing', 'captcha']] } : {}),
      ...(status === 'limited' ? { http_status: 200, status: 429 } : {}),
      outbound_protection: ['partial', 'bing-cooldown', 'bing-cooldown-and-error'].includes(status)
        ? partialProtection(status) : protection };
    const text = JSON.stringify(status === 'conflict' ? { error: { kind: 'lock_busy' } } : structuredContent);
    return reply({ content: [{ type: 'text', text }], structuredContent });
  }
  return { dir, plan, calls, run: id => capture(['--live-once', plan, id, dir], token, send),
    strict: id => capture(['--strict-day-once', plan, id, dir], token, send),
    record: id => join(dir, id + '.json') };
}

test('current strict captures require the separate plan and stop on leaked results', async t => {
  for (const status of [200, 'leak', 429]) {
    const f = fixture(t, status);
    const first = 'current-zh-01';
    await assert.rejects(f.strict(first));
    writeFileSync(f.plan, readFileSync(currentPlan));
    await assert.rejects(f.run(first));
    await assert.rejects(f.strict('strict_day-zh-01'));
    assert.equal(f.calls.length, 0);
    if (status === 200) {
      await f.strict(first);
      await f.strict('current-en-01');
      const scorer = fileURLToPath(new URL('../scripts/spec82-date-benchmark.py', import.meta.url));
      const report = JSON.parse(execFileSync(python, ['-B', scorer, '--strict-plan', f.plan,
        '--strict-captures', f.record(first), '--strict-captures', f.record('current-en-01')])).strict_day;
      assert.equal(report.mode, 'synthetic');
      assert.equal(report.latency.timed, 2);
      assert.equal(report.latency.within_proposal, null);
      assert.deepEqual(report.statuses, { empty: 2, not_run: 28 });
    } else {
      await assert.rejects(f.strict(first));
      await assert.rejects(f.strict('current-zh-02'));
      assert.equal(f.calls.filter(c => c[2] === 'POST').length, 3);
      const stopped = JSON.parse(execFileSync(python, ['-B', script, '--inspect-stopped', f.dir]));
      assert.equal(stopped.nonverified, status === 'leak' ? 1 : 0);
      assert.equal(stopped.status, status === 'leak' ? 'returned' : 'refused');
    }
  }
});

test('SDK envelopes survive collection and multi-file Python scoring', async t => {
  const f = fixture(t);
  const ids = queries.filter(q => !q.reference_clock).map(q => q.id);
  assert.equal(ids.length, 120);
  for (const id of ids) await f.run(id);
  const report = JSON.parse(execFileSync(python, ['-B', script, '--captures', ...ids.map(f.record)]));
  assert.equal(report.mode, 'synthetic');
  assert.deepEqual(report.overall.statuses, { empty: 120, not_run: 30 });
  assert.equal(report.input_sha256.length, 120);
  const { response } = JSON.parse(readFileSync(f.record(ids[0]))).attempts[0];
  assert.deepEqual(JSON.parse(response.content[0].text), response.structuredContent);
  assert.equal(f.calls.filter(c => c[2] === 'DELETE').length, 120);
  const count = f.calls.length;
  await assert.rejects(f.run(ids[0]));
  assert.equal(f.calls.length, count);
});

test('conflicts and masked limits leave the batch stopped before any subsequent SDK request', async t => {
  for (const status of ['conflict', 'limited', 'masked']) {
    const f = fixture(t, status);
    await assert.rejects(f.run(queries[0].id));
    const count = f.calls.length;
    assert.ok(count > 0);
    await assert.rejects(f.run(queries[1].id));
    assert.equal(f.calls.length, count);
    const [attempt] = JSON.parse(readFileSync(f.record(queries[0].id))).attempts;
    if (status === 'conflict') assert.equal(attempt.failure, 'invalid_response');
    else assert.ok(attempt.response);
    const stopped = JSON.parse(execFileSync(python, ['-B', script, '--inspect-stopped', f.dir]));
    assert.equal(stopped.status, status === 'masked' ? 'degraded' : 'invalid_response');
    if (status === 'masked') assert.deepEqual(stopped.engine_stops, ['captcha']);
  }
});

test('historical, unknown, altered and preexisting records cause no traffic', async t => {
  const f = fixture(t);
  await assert.rejects(f.run(queries.find(q => q.reference_clock).id));
  await assert.rejects(f.run('../unknown'));
  writeFileSync(f.plan, raw.toString() + ' ');
  await assert.rejects(f.run(queries[0].id));
  writeFileSync(f.plan, raw);
  writeFileSync(f.record(queries[0].id), 'existing');
  await assert.rejects(f.run(queries[0].id));
  assert.equal(readFileSync(f.record(queries[0].id), 'utf8'), 'existing');
  assert.equal(f.calls.length, 0);
});

for (const status of [302, 429, 503, 'partial', 'degraded']) test('stops batch on ' + status, async t => {
  const f = fixture(t, status);
  await assert.rejects(f.run(queries[0].id));
  await assert.rejects(f.run(queries[1].id));
  const record = readFileSync(f.record(queries[0].id), 'utf8');
  assert.equal(record.includes(token), false);
  const attempt = JSON.parse(record).attempts[0];
  if (status === 'partial') assert.equal(attempt.response.structuredContent.outbound_protection.status, status);
  else if (status === 'degraded') assert.equal(attempt.response.structuredContent.degraded, true);
  else assert.equal(attempt.failure, status === 503 ? 'upstream_error' : 'refused');
  assert.equal(f.calls.filter(c => c[2] === 'POST').length, 3);
  assert.ok(f.calls.every(c => c[0] === 'http://127.0.0.1:8930/mcp' && c[1] === 'manual'));
});

test('Bing-only cooldown stays partial but does not stop later planned queries', async t => {
  const f = fixture(t, 'bing-cooldown');
  const ids = queries.filter(q => !q.reference_clock).slice(0, 2).map(q => q.id);
  await f.run(ids[0]);
  await f.run(ids[1]);
  assert.equal(f.calls.filter(c => c[2] === 'POST').length, 6);
  for (const id of ids) {
    const attempt = JSON.parse(readFileSync(f.record(id), 'utf8')).attempts[0];
    assert.equal(attempt.response.structuredContent.outbound_protection.status, 'partial');
    assert.equal(attempt.response.structuredContent.results.length, 1);
  }
  const report = JSON.parse(execFileSync(python, ['-B', script, '--captures', ...ids.map(f.record)]));
  assert.equal(report.nonhistorical.partial_responses, 2);
  assert.equal(report.nonhistorical.nonpartial_success_rate, 0);
});

test('Bing cooldown plus another failing engine still stops the batch', async t => {
  const f = fixture(t, 'bing-cooldown-and-error');
  await assert.rejects(f.run(queries[0].id));
  const count = f.calls.length;
  await assert.rejects(f.run(queries[1].id));
  assert.equal(f.calls.length, count);
});

test('strict-day Bing cooldown stays unverified and allows the next planned query', async t => {
  const f = fixture(t, 'bing-cooldown');
  writeFileSync(f.plan, readFileSync(currentPlan));
  const ids = ['current-zh-01', 'current-zh-02'];
  await f.strict(ids[0]);
  await f.strict(ids[1]);
  const report = JSON.parse(execFileSync(python, ['-B', fileURLToPath(new URL('../scripts/spec82-date-benchmark.py', import.meta.url)),
    '--strict-plan', f.plan, '--strict-captures', f.record(ids[0]), '--strict-captures', f.record(ids[1])]));
  assert.deepEqual(report.strict_day.statuses, { invalid_response: 2, not_run: 28 });
  assert.equal(f.calls.filter(c => c[2] === 'POST').length, 6);
});

for (const status of ['rate_limited', 'budget_storage_error', 'budget_clock_invalid',
  'budget_clock_regression', 'budget_period_changed']) test('provider stop despite retryable envelope: ' + status, async t => {
  const f = fixture(t, { provider: 'baidu', status, diagnostic: 'private diagnostic' });
  await assert.rejects(f.run(queries[0].id));
  await assert.rejects(f.run(queries[1].id));
  assert.equal(f.calls.filter(c => c[2] === 'POST').length, 3);
  const raw = execFileSync(python, ['-B', script, '--inspect-stopped', f.dir], { encoding: 'utf8' });
  assert.equal(raw.includes('private diagnostic'), false);
  const report = JSON.parse(raw);
  assert.equal(report.status, 'degraded');
  assert.deepEqual(report.provider_statuses, { baidu: status });
});

test('local quota and timeout permit an otherwise complete batch', async t => {
  for (const status of ['budget_exhausted', 'timeout']) {
    const f = fixture(t, { provider: 'baidu', status });
    await f.run(queries[0].id);
    await f.run(queries[1].id);
  }
});

test('operator endpoint override is restricted and reaches the named WAG host', async t => {
  const previous = process.env.GATEWAY_EVAL_URL;
  t.after(() => {
    if (previous === undefined) delete process.env.GATEWAY_EVAL_URL;
    else process.env.GATEWAY_EVAL_URL = previous;
  });
  process.env.GATEWAY_EVAL_URL = 'http://yosef-server:8930/mcp';
  const f = fixture(t);
  await f.run(queries[0].id);
  assert.ok(f.calls.length > 0);
  assert.ok(f.calls.every(c => c[0] === 'http://yosef-server:8930/mcp'));
});

test('operator endpoint override rejects credentials, routes and unknown hosts', async t => {
  const previous = process.env.GATEWAY_EVAL_URL;
  t.after(() => {
    if (previous === undefined) delete process.env.GATEWAY_EVAL_URL;
    else process.env.GATEWAY_EVAL_URL = previous;
  });
  for (const value of [
    'https://yosef-server:8930/mcp',
    'http://yosef-server:8930/other',
    'http://user@yosef-server:8930/mcp',
    'http://192.168.50.2:8930/mcp',
  ]) {
    process.env.GATEWAY_EVAL_URL = value;
    const f = fixture(t);
    await assert.rejects(f.run(queries[0].id));
    assert.equal(f.calls.length, 0);
  }
});
