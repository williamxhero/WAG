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
    return reply({ content: [{ type: 'text', text: 'retained' }], structuredContent: {
      query: params.arguments.query, results: [], retryable: status !== 'partial',
      ...(typeof status === 'object' ? { provider_attempts: [status] } : {}),
      ...(status === 'degraded' ? { degraded: true } : {}),
      outbound_protection: status === 'partial' ? { ...protection, status, retryable: false } : protection } });
  }
  return { dir, plan, calls, run: id => capture(['--live-once', plan, id, dir], token, send),
    record: id => join(dir, id + '.json') };
}

test('SDK envelopes survive collection and multi-file Python scoring', async t => {
  const f = fixture(t);
  const ids = queries.filter(q => !q.reference_clock).map(q => q.id);
  assert.equal(ids.length, 120);
  for (const id of ids) await f.run(id);
  const report = JSON.parse(execFileSync(python, ['-B', script, '--captures', ...ids.map(f.record)]));
  assert.equal(report.mode, 'synthetic');
  assert.deepEqual(report.overall.statuses, { empty: 120, not_run: 30 });
  assert.equal(report.input_sha256.length, 120);
  assert.equal(JSON.parse(readFileSync(f.record(ids[0]))).attempts[0].response.content[0].text, 'retained');
  assert.equal(f.calls.filter(c => c[2] === 'DELETE').length, 120);
  const count = f.calls.length;
  await assert.rejects(f.run(ids[0]));
  assert.equal(f.calls.length, count);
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
