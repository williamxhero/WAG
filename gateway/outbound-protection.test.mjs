import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { createOutboundProtectionState, ProtectionError } from './outbound-protection.mjs';

const root = '/var/lib/wag-route-probe';
const manifestPath = '/protected/manifest.json';
const descriptor = { version: 2, contract: 'wag.outbound.v2', artifact_digest: 'a'.repeat(64),
  config_digest: 'b'.repeat(64), registry_digest: 'c'.repeat(64) };

async function fixture(t, source, config = {}) {
  const directory = await mkdtemp(path.join(tmpdir(), 'wag-protection-protocol-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const pythonPath = path.join(directory, 'protocol-command');
  await writeFile(pythonPath, '#!' + process.execPath + '\n' + source, { mode: 0o700 });
  return createOutboundProtectionState({ root, manifestPath, pythonPath, ...config });
}

function refused(reason) {
  return error => error instanceof ProtectionError && error.reason === reason
    && error.message === 'SearXNG protection state unavailable';
}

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

test('snapshot command has isolated flags and parses the approved descriptor', { skip: process.platform === 'win32' }, async t => {
  const value = { enabled: true, descriptor };
  const state = await fixture(t, "const assert = require('node:assert/strict'); assert.deepEqual(process.argv.slice(2,5), ['-I', '-S', '-B']); console.log(" + JSON.stringify(JSON.stringify(value)) + ");");
  assert.deepEqual(await state.snapshot(), value);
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
