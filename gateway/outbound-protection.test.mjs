import test from 'node:test';
import assert from 'node:assert/strict';
import { copyFile, mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { createOutboundProtectionState, parseProtectionJson, ProtectionError } from './outbound-protection.mjs';

const root = '/var/lib/wag-route-probe';
const manifestPath = '/protected/manifest.json';
const manifestDigest = '9'.repeat(64);
const descriptor = { version: 2, contract: 'wag.outbound.v2', artifact_digest: 'a'.repeat(64),
  config_digest: 'b'.repeat(64), registry_digest: 'c'.repeat(64) };

async function fixture(t, source, config = {}) {
  const directory = await mkdtemp(path.join(tmpdir(), 'wag-protection-protocol-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const pythonPath = path.join(directory, 'protocol-command');
  await writeFile(pythonPath, '#!' + process.execPath + '\n' + source, { mode: 0o700 });
  return createOutboundProtectionState({ root, manifestPath, manifestDigest, pythonPath, ...config });
}

function refused(reason) {
  return error => error instanceof ProtectionError && error.reason === reason
    && error.message === 'SearXNG protection state unavailable';
}

test('protected JSON preserves independent objects and ignores structural text inside strings', () => {
  const text = '[{"x": 1.0, "label": "{\\"x\\":2}"}, {"x" : 1e-2}]';
  assert.deepEqual(parseProtectionJson(Buffer.from(text)), JSON.parse(text));
  assert.throws(() => parseProtectionJson(Buffer.from('[{"x":0,"\\u0078" :1}]')), SyntaxError);
  assert.throws(() => parseProtectionJson(Buffer.from([34, 255, 34])), TypeError);
});

test('CLI rejects ambiguous success, descriptor and refusal fields', { skip: process.platform === 'win32' }, async t => {
  for (const [response, code] of [
    [JSON.stringify({ enabled: true, descriptor }).replace('"version"', '"version":1,"\\u0076ersion"'), 0],
    ['{"error":true,"reason":"storage_error","reason":"lock_busy"}', 1],
  ]) {
    const state = await fixture(t, 'console.log(' + JSON.stringify(response) + '); process.exitCode=' + code);
    await assert.rejects(state.snapshot(), refused('parse_error'));
  }
  const state = await fixture(t, 'console.log(\'{"success":false,"success":true}\')');
  await assert.rejects(state.consumeReleaseIngress('e'.repeat(32)), refused('parse_error'));
});

test('public evidence requires a timezone and a native search reason', { skip: process.platform === 'win32' }, async t => {
  const evidence = { version: 2, release_id: 'e'.repeat(32), artifact_digest: descriptor.artifact_digest,
    config_digest: descriptor.config_digest, checked_at: '2026-12-25T01:02:03.456789+00:00', age_s: 0.125,
    search: { status: 'refused', reason: 'lock_busy', result_count: null, responsive_engine_count: null,
      protection_status: 'refused', quality_evidence_digest: null }, egress: { status: 'not_checked', reason: null } };
  for (const change of [{}, { checked_at: '2026-12-25T01:02:03' },
    { search: { ...evidence.search, reason: 'unsafe_interpreter' } }]) {
    const value = { enabled: true, descriptor, public_snapshot: { ...evidence, ...change } };
    const state = await fixture(t, 'console.log(' + JSON.stringify(JSON.stringify(value)) + ')');
    if (Object.keys(change).length) await assert.rejects(state.snapshot(), refused('invalid_response'));
    else assert.deepEqual(await state.snapshot(), value);
  }
});

test('off state performs no subprocess and cannot consume an ingress receipt', async () => {
  const state = createOutboundProtectionState({ root });
  assert.deepEqual(await state.snapshot(), { enabled: false });
  await assert.rejects(state.consumeReleaseIngress('e'.repeat(32)), refused('manifest_required'));
  await assert.rejects(state.consumeReleaseIngress('bad'), TypeError);
});

test('protected state needs an explicit absolute interpreter', async () => {
  const state = createOutboundProtectionState({ root, manifestPath, pythonPath: 'python3' });
  await assert.rejects(state.snapshot(), refused('unsafe_interpreter'));
});

test('both operations reject unpinned production manifests before spawn', async () => {
  for (const digest of [undefined, '', 'a'.repeat(63), 'a'.repeat(65), 'G'.repeat(64), 42]) {
    const state = createOutboundProtectionState({ root, manifestPath, pythonPath: process.execPath, manifestDigest: digest });
    await assert.rejects(state.snapshot(), refused('provenance_error'));
    await assert.rejects(state.consumeReleaseIngress('e'.repeat(32)), refused('provenance_error'));
  }
  const orphan = createOutboundProtectionState({ root, manifestDigest, pythonPath: process.execPath });
  await assert.rejects(orphan.snapshot(), refused('manifest_required'));
});

test('snapshot and consumption pass the exact approved digest', { skip: process.platform === 'win32' }, async t => {
  const state = await fixture(t, `
    const assert = require('node:assert/strict');
    assert.deepEqual(process.argv.slice(-2), ['--manifest-digest', '${manifestDigest}']);
    console.log(JSON.stringify(process.argv[6] === 'snapshot'
      ? { enabled: true, descriptor: ${JSON.stringify(descriptor)} } : { success: true }));
  `);
  assert.deepEqual(await state.snapshot(), { enabled: true, descriptor });
  assert.deepEqual(await state.consumeReleaseIngress('e'.repeat(32)), { success: true });
});

test('snapshot command has isolated flags and parses the approved descriptor', { skip: process.platform === 'win32' }, async t => {
  const value = { enabled: true, descriptor };
  const state = await fixture(t, "const assert = require('node:assert/strict'); assert.deepEqual(process.argv.slice(2,5), ['-I', '-S', '-B']); console.log(" + JSON.stringify(JSON.stringify(value)) + ");");
  assert.deepEqual(await state.snapshot(), value);
});

test('staged gateway resolves the protection CLI under the release scripts inventory', { skip: process.platform === 'win32' }, async t => {
  const installation = await mkdtemp(path.join(tmpdir(), 'wag-installed-protection-'));
  t.after(() => rm(installation, { recursive: true, force: true }));
  const gateway = path.join(installation, 'runtime', 'gateway');
  const module = path.join(gateway, 'outbound-protection.mjs');
  const cli = path.join(installation, 'scripts', 'searxng-protection-state.py');
  await mkdir(gateway, { recursive: true });
  await copyFile(new URL('./outbound-protection.mjs', import.meta.url), module);
  const pythonPath = path.join(installation, 'verify-argv');
  await writeFile(pythonPath, `#!${process.execPath}
require('node:assert/strict').equal(process.argv[5], ${JSON.stringify(cli)});
console.log(${JSON.stringify(JSON.stringify({ enabled: true, descriptor }))});
`, { mode: 0o700 });
  const staged = await import(pathToFileURL(module));
  const state = staged.createOutboundProtectionState({ root, manifestPath, manifestDigest, pythonPath });
  assert.deepEqual(await state.snapshot(), { enabled: true, descriptor });
});

test('subprocess failures omit child details and enforce parsing, size and timeout', { skip: process.platform === 'win32' }, async t => {
  for (const [source, reason, options] of [
    ["console.error('private message'); process.exit(3);", 'cli_error'],
    ["console.log('invalid secret text');", 'parse_error'],
    ["console.log('x'.repeat(17000));", 'output_too_large'],
    ["setTimeout(() => {}, 10000);", 'timeout', { timeoutMs: 80 }],
    ["console.log(JSON.stringify({error:true,reason:'lock_busy',detail:'private'})); process.exitCode=1;", 'invalid_response'],
    ["console.log(JSON.stringify({error:true,reason:'lock_busy'})); process.exitCode=1;", 'lock_busy'],
    ["console.log(JSON.stringify({enabled:true,unknown:'private'}));", 'invalid_response'],
  ]) {
    await t.test(reason, async t => {
      const state = await fixture(t, source, options);
      await assert.rejects(state.snapshot(), refused(reason));
    });
  }
});

test('readiness cancellation stops the snapshot command', { skip: process.platform === 'win32' }, async t => {
  const state = await fixture(t, 'setTimeout(() => {}, 10000);');
  const controller = new AbortController();
  const operation = state.snapshot({ signal: controller.signal });
  controller.abort();
  await assert.rejects(operation, refused('timeout'));
});
