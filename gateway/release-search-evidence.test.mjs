import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import { mkdir, mkdtemp, readFile, realpath, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { replayReleaseSearch } from './release-search-evidence.mjs';

const checkedAt = '2026-12-05T10:00:00Z';
const now = () => Date.parse(checkedAt) + 1000;
const releaseId = 'd'.repeat(32);
const descriptor = { version: 2, contract: 'wag.outbound.v2', artifact_digest: 'a'.repeat(64),
  registry_digest: 'b'.repeat(64), config_digest: 'c'.repeat(64) };

async function fixture(t) {
  const root = await realpath(await mkdtemp(path.join(tmpdir(), 'wag-release-replay-')));
  t.after(() => rm(root, { recursive: true, force: true }));
  const transaction = path.join(root, 'releases/runtime-fixture');
  await mkdir(transaction, { recursive: true });
  const state = { schema: 1, status: 'activated', root, release_id: releaseId, protection: descriptor };
  await writeFile(path.join(transaction, 'state.json'), JSON.stringify(state));
  await writeFile(path.join(root, '.release-pending'), transaction);
  const payload = { query: 'reviewed query', release_id: releaseId, backend_transactions: 1, results: [
    { title: 'Article', url: 'https://publisher.test/story', source: { url: 'https://publisher.test/story' } },
  ], outbound_protection: { ...descriptor, enabled: true, status: 'complete', retryable: true, engines: [] },
  telemetry: { first_valid_result_ms: 790, stages_ms: { search_ms: 700 } } };
  const record = { schema: 1, release_id: releaseId, checked_at: checkedAt, total_ms: 850,
    artifact_digest: descriptor.artifact_digest, config_digest: descriptor.config_digest, payload };
  const bytes = JSON.stringify(record);
  const file = path.join(transaction, 'search-evidence.json');
  await writeFile(file, bytes);
  const public_snapshot = { release_id: releaseId, checked_at: checkedAt, age_s: 1,
    artifact_digest: descriptor.artifact_digest, config_digest: descriptor.config_digest,
    search: { quality_evidence_digest: createHash('sha256').update(bytes).digest('hex'), protection_status: 'complete' } };
  const protectionState = { snapshot: async () => ({ enabled: true, descriptor, public_snapshot }) };
  return { args: { root, transaction, releaseId, query: payload.query, protectionState, now },
    payload, public_snapshot, file, state };
}

test('replay returns original results and elapsed time with zero new backend transactions', async t => {
  const { args, payload } = await fixture(t);
  const result = await replayReleaseSearch(args);
  assert.deepEqual(result.payload, payload);
  assert.equal(result.total_ms, 850);
  assert.equal(result.first_valid_result_ms, 790);
  assert.equal(result.stages_ms.search_ms, 700);
  assert.equal(result.release_id, releaseId);
  assert.equal(result.evidence_reused, true);
  assert.equal(result.backend_transactions, 0);
  assert.equal(result.original_backend_transactions, 1);
});

test('replay rejects stale, mismatched, tampered and superseded evidence', async t => {
  for (const variant of ['stale', 'wrong-query', 'wrong-release', 'tamper', 'superseded', 'wrong-config']) {
    await t.test(variant, async t => {
      const { args, file, public_snapshot } = await fixture(t);
      if (variant === 'stale') args.now = () => Date.parse(checkedAt) + 61000;
      if (variant === 'wrong-query') args.query = 'different query';
      if (variant === 'wrong-release') args.releaseId = 'e'.repeat(32);
      if (variant === 'tamper') await writeFile(file, '{"results":[]}');
      if (variant === 'superseded') await writeFile(path.join(args.root, '.release-pending'), '/superseded');
      if (variant === 'wrong-config') public_snapshot.config_digest = 'e'.repeat(64);
      await assert.rejects(replayReleaseSearch(args), { kind: 'release_evidence_unavailable', retryable: false });
    });
  }
});

test('replay rejects a symbolic evidence path', { skip: process.platform === 'win32' }, async t => {
  const { args, file } = await fixture(t);
  const bytes = await readFile(file);
  const other = path.join(args.root, 'other-evidence.json');
  await writeFile(other, bytes);
  await rm(file);
  await symlink(other, file);
  await assert.rejects(replayReleaseSearch(args), { kind: 'release_evidence_unavailable' });
});
