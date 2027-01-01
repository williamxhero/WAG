import assert from 'node:assert/strict';
import test from 'node:test';
import { createHash } from 'node:crypto';
import { mkdir, mkdtemp, readFile, realpath, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { evaluateCase, searchQualityChecks } from './eval-case.mjs';
import { replayReleaseSearch } from './release-search-evidence.mjs';

const checkedAt = '2026-12-05T10:00:00Z';
const now = () => Date.parse(checkedAt) + 1000;
const releaseId = 'd'.repeat(32);
const descriptor = { version: 2, contract: 'wag.outbound.v2', artifact_digest: 'a'.repeat(64),
  registry_digest: 'b'.repeat(64), config_digest: 'c'.repeat(64) };

async function fixture(t, url = 'https://publisher.test/story', { secondaryEngine = true } = {}) {
  const root = await realpath(await mkdtemp(path.join(tmpdir(), 'wag-release-replay-')));
  t.after(() => rm(root, { recursive: true, force: true }));
  const transaction = path.join(root, 'releases/runtime-fixture');
  await mkdir(transaction, { recursive: true });
  await mkdir(path.join(root, 'eval'));
  const sample = path.join(root, 'eval/samples.json');
  const search = { query: 'reviewed query', expected_domain: 'publisher.test' };
  const samples = JSON.stringify({ search });
  await writeFile(sample, samples);
  const manifestPath = path.join(root, 'manifest.json');
  const manifestDigest = createHash('sha256').update(JSON.stringify(descriptor)).digest('hex');
  const state = { schema: 1, status: 'activated', root, release_id: releaseId,
    protection: { ...descriptor, manifest: manifestPath, manifest_sha256: manifestDigest },
    inventory: { 'eval/samples.json': { sha256: createHash('sha256').update(samples).digest('hex') } } };
  await writeFile(path.join(transaction, 'state.json'), JSON.stringify(state));
  await writeFile(path.join(root, '.release-pending'), transaction);
  const engines = [['bing', 'general', 'ok'], ['bing', 'news', 'ok'], ...(secondaryEngine ? [['yandex', 'general', 'empty']] : [])]
    .map(([engine, category, outcome]) => ({ engine, category, outcome, status: 'admitted', reason: null,
      reservations: 1, connection_attempts: 1, http_attempts: 1, result_count: outcome === 'ok' ? 1 : 0,
      elapsed_s: 0.1, deadline_exceeded: false }));
  const payload = { query: search.query, release_id: releaseId, backend_transactions: 1, results: [
    { title: 'Article', url, source: { url, host: new URL(url).hostname }, retrieved_at: checkedAt,
      temporal_evidence: [{ kind: 'retrieved_at', value: checkedAt, source: 'gateway.clock' }] },
  ], outbound_protection: { ...descriptor, enabled: true, status: 'complete', retryable: true, engines },
  telemetry: { first_valid_result_ms: 790, stages_ms: { search_ms: 700 } } };
  const record = { schema: 1, release_id: releaseId, checked_at: checkedAt, total_ms: 850,
    artifact_digest: descriptor.artifact_digest, config_digest: descriptor.config_digest, payload };
  const bytes = JSON.stringify(record);
  const file = path.join(transaction, 'search-evidence.json');
  await writeFile(file, bytes);
  const public_snapshot = { release_id: releaseId, checked_at: checkedAt, age_s: 1,
    artifact_digest: descriptor.artifact_digest, config_digest: descriptor.config_digest,
    search: { quality_evidence_digest: createHash('sha256').update(bytes).digest('hex'), protection_status: 'complete',
      status: secondaryEngine ? 'passed' : 'degraded', result_count: 1, responsive_engine_count: secondaryEngine ? 2 : 1 } };
  const protectionState = { manifestPath, manifestDigest, snapshot: async () => ({ enabled: true, descriptor, public_snapshot }) };
  return { args: { root, transaction, releaseId, query: search.query, expectedDomain: search.expected_domain, protectionState, now },
    payload, public_snapshot, file, sample };
}

test('a late second engine cannot satisfy the release minimum even with matching digests', async t => {
  const { args, file, public_snapshot } = await fixture(t);
  const record = JSON.parse(await readFile(file, 'utf8'));
  record.payload.outbound_protection.engines.at(-1).deadline_exceeded = true;
  const bytes = JSON.stringify(record);
  await writeFile(file, bytes);
  public_snapshot.search.quality_evidence_digest = createHash('sha256').update(bytes).digest('hex');
  await assert.rejects(replayReleaseSearch(args), { kind: 'release_evidence_unavailable', retryable: false });
  public_snapshot.search.responsive_engine_count = 1;
  await assert.rejects(replayReleaseSearch(args), { kind: 'release_evidence_unavailable', retryable: false });
  public_snapshot.search.status = 'degraded';
  assert.equal((await replayReleaseSearch(args)).release_search_status, 'degraded');
});

test('replay rejects duplicate fields even when the file digests match', async t => {
  for (const target of ['state', 'sample', 'record']) {
    const { args, sample, file, public_snapshot } = await fixture(t);
    const stateFile = path.join(args.transaction, 'state.json');
    const state = await readFile(stateFile, 'utf8');
    if (target === 'state') {
      await writeFile(stateFile, state.replace('{', '{"status":"rolled_back",'));
    } else if (target === 'sample') {
      const bytes = (await readFile(sample, 'utf8')).replace('{', '{"search":null,');
      await writeFile(sample, bytes);
      const parsed = JSON.parse(state);
      parsed.inventory['eval/samples.json'].sha256 = createHash('sha256').update(bytes).digest('hex');
      await writeFile(stateFile, JSON.stringify(parsed));
    } else {
      const bytes = (await readFile(file, 'utf8')).replace('"payload":{', '"payload":{"backend_transactions":2,');
      await writeFile(file, bytes);
      public_snapshot.search.quality_evidence_digest = createHash('sha256').update(bytes).digest('hex');
    }
    await assert.rejects(replayReleaseSearch(args), { kind: 'release_evidence_unavailable', retryable: false });
  }
});

test('replay rejects a different manifest path or byte digest before reading a snapshot', async t => {
  const { args } = await fixture(t);
  const reformatted = createHash('sha256').update(JSON.stringify(descriptor) + '\n').digest('hex');
  let calls = 0;
  for (const change of [{ manifestPath: path.join(args.root, 'other.json') },
    { manifestDigest: reformatted }, { manifestDigest: undefined }]) {
    const protectionState = { ...args.protectionState, ...change, snapshot() { calls++; } };
    await assert.rejects(replayReleaseSearch({ ...args, protectionState }),
      { kind: 'release_evidence_unavailable', retryable: false });
  }
  assert.equal(calls, 0);
});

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
  assert.equal(result.release_search_status, 'passed');
});

test('replay observes the native lifetime even when the wall clock lags', async t => {
  const { args, public_snapshot } = await fixture(t);
  public_snapshot.age_s = 59.5;
  const snapshot = args.protectionState.snapshot;
  let calls = 0;
  args.protectionState.snapshot = async () => { calls++; return snapshot(); };
  for (const elapsed of [499, 500, -1, NaN]) {
    const times = [1000, 1100, 1000 + elapsed];
    const replay = replayReleaseSearch({ ...args, monotonicNow: () => times.shift() });
    if (elapsed === 499) assert.equal((await replay).backend_transactions, 0);
    else await assert.rejects(replay, { kind: 'release_evidence_unavailable', retryable: false });
  }
  assert.equal(calls, 4);
});

test('committed replay requires the current transaction and no pending release', async t => {
  const { args } = await fixture(t);
  const stateFile = path.join(args.transaction, 'state.json');
  const state = JSON.parse(await readFile(stateFile));
  await writeFile(stateFile, JSON.stringify({ ...state, status: 'committed' }));
  const pending = path.join(args.root, '.release-pending');
  await rm(pending);
  await writeFile(path.join(args.root, '.release-current'), args.transaction);
  assert.equal((await replayReleaseSearch(args)).backend_transactions, 0);
  const snapshot = args.protectionState.snapshot;
  let calls = 0;
  args.protectionState.snapshot = async () => {
    calls++;
    await writeFile(pending, args.transaction);
    return snapshot();
  };
  for (let i = 0; i < 2; i++) {
    await assert.rejects(replayReleaseSearch(args), { kind: 'release_evidence_unavailable', retryable: false });
  }
  assert.equal(calls, 1);
});

test('replay rejects changes while reading the native snapshot even with an unchanged pointer', async t => {
  for (const variant of ['restoring', 'changed-binding', 'changed-samples', 'expired']) {
    await t.test(variant, async t => {
      const { args, sample } = await fixture(t);
      const snapshot = args.protectionState.snapshot;
      const stateFile = path.join(args.transaction, 'state.json');
      const state = JSON.parse(await readFile(stateFile));
      let reads = 0;
      if (variant === 'expired') args.now = () => ++reads === 1 ? now() : Date.parse(checkedAt) + 60000;
      args.protectionState.snapshot = async () => {
        if (variant === 'restoring') await writeFile(stateFile, JSON.stringify({ ...state, status: 'restoring' }));
        if (variant === 'changed-binding') {
          state.protection.manifest_sha256 = 'f'.repeat(64);
          await writeFile(stateFile, JSON.stringify(state));
        }
        if (variant === 'changed-samples') await writeFile(sample, '{}');
        return snapshot();
      };
      await assert.rejects(replayReleaseSearch(args), { kind: 'release_evidence_unavailable', retryable: false });
    });
  }
});

test('replay rejects stale, mismatched, tampered and superseded evidence', async t => {
  for (const variant of ['stale', 'wrong-query', 'wrong-domain', 'changed-samples', 'wrong-release',
    'tamper', 'superseded', 'wrong-snapshot-release', 'wrong-config', 'wrong-results', 'wrong-responsive-engine-count']) {
    await t.test(variant, async t => {
      const { args, file, sample, public_snapshot } = await fixture(t);
      if (variant === 'stale') args.now = () => Date.parse(checkedAt) + 61000;
      if (variant === 'wrong-query') args.query = 'different query';
      if (variant === 'wrong-domain') args.expectedDomain = 'other.test';
      if (variant === 'changed-samples') await writeFile(sample, JSON.stringify({ search: { query: args.query, expected_domain: 'other.test' } }));
      if (variant === 'wrong-release') args.releaseId = 'e'.repeat(32);
      if (variant === 'wrong-snapshot-release') public_snapshot.release_id = 'e'.repeat(32);
      if (variant === 'tamper') await writeFile(file, '{"results":[]}');
      if (variant === 'superseded') await writeFile(path.join(args.root, '.release-pending'), '/superseded');
      if (variant === 'wrong-config') public_snapshot.config_digest = 'e'.repeat(64);
      if (variant === 'wrong-results') public_snapshot.search.result_count = 2;
      if (variant === 'wrong-responsive-engine-count') public_snapshot.search.responsive_engine_count = 3;
      await assert.rejects(replayReleaseSearch(args), { kind: 'release_evidence_unavailable', retryable: false });
    });
  }
});

test('replay rechecks source quality without trying another search', async t => {
  const { args } = await fixture(t, 'https://another.test/report/publisher.test');
  const result = await evaluateCase({
    retry: false, retryQuality: false,
    run: () => replayReleaseSearch(args),
    quality: payload => {
      const checks = searchQualityChecks(payload, args.expectedDomain);
      return { passed: checks.every(check => check.passed), checks };
    },
  });
  assert.equal(result.status, 'failed');
  assert.equal(result.attempts, 1);
  assert.equal(result.evidence_reused, true);
  assert.equal(result.backend_transactions, 0);
  assert.deepEqual(result.quality.checks.filter(check => !check.passed).map(check => check.name), ['expected-domain']);
});

test('replay preserves degraded recorded supply when every result quality assertion passes', async t => {
  const { args, public_snapshot } = await fixture(t, undefined, { secondaryEngine: false });
  const result = await evaluateCase({
    retry: false, retryQuality: false,
    run: () => replayReleaseSearch(args),
    quality: payload => {
      const checks = searchQualityChecks(payload, args.expectedDomain);
      return { passed: checks.every(check => check.passed), checks };
    },
  });
  assert.equal(result.status, 'failed');
  assert.equal(result.degraded, true);
  assert.equal(result.release_search_status, 'degraded');
  assert.equal(result.attempts, 1);
  assert.equal(result.backend_transactions, 0);
  assert.deepEqual(result.quality.checks.filter(check => !check.passed).map(check => check.name), ['recorded-release-supply']);
  public_snapshot.search.status = 'passed';
  await assert.rejects(replayReleaseSearch(args), { kind: 'release_evidence_unavailable', retryable: false });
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
