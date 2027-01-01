import { createHash } from 'node:crypto';
import { constants, promises as fs } from 'node:fs';
import path from 'node:path';
import { expectedSearchHostname } from './eval-case.mjs';
import { isReleaseId, parseProtectionJson, parseSearchProtection, responsiveEngineCount, RELEASE_MINIMUM_ENGINES } from './outbound-protection.mjs';

function unavailable() {
  return Object.assign(new Error('No matching release search evidence is available'), {
    kind: 'release_evidence_unavailable', retryable: false,
  });
}

async function readBounded(file, limit, signal) {
  signal?.throwIfAborted();
  if (await fs.realpath(file) !== file) throw unavailable();
  const handle = await fs.open(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const info = await handle.stat();
    if (!info.isFile() || info.size > limit) throw unavailable();
    const bytes = Buffer.alloc(info.size + 1);
    let length = 0;
    while (length < bytes.length) {
      signal?.throwIfAborted();
      const { bytesRead } = await handle.read(bytes, length, bytes.length - length, null);
      if (bytesRead === 0) break;
      length += bytesRead;
    }
    if (length !== info.size) throw unavailable();
    return bytes.subarray(0, length);
  } finally {
    await handle.close();
  }
}

export async function replayReleaseSearch({ root, transaction, releaseId, query, expectedDomain, protectionState,
  signal, now = Date.now, monotonicNow = () => performance.now() }) {
  try {
    if (!isReleaseId(releaseId) || !protectionState || !path.isAbsolute(root)
        || await fs.realpath(root) !== root) throw unavailable();
    const releases = path.join(root, 'releases');
    if (typeof transaction !== 'string' || path.dirname(transaction) !== releases
        || !path.basename(transaction).startsWith('runtime-') || path.normalize(transaction) !== transaction
        || await fs.realpath(transaction) !== transaction) throw unavailable();
    const stateFile = path.join(transaction, 'state.json');
    const stateBytes = await readBounded(stateFile, 512 * 1024, signal);
    const state = parseProtectionJson(stateBytes);
    if (state.schema !== 1 || state.root !== root || state.release_id !== releaseId
        || !['activated', 'committed'].includes(state.status)) throw unavailable();
    const pending = path.join(root, '.release-pending');
    const committed = state.status === 'committed';
    const pointer = committed ? path.join(root, '.release-current') : pending;
    async function checkPointer() {
      if ((await readBounded(pointer, 4096, signal)).toString('utf8').trim() !== transaction) throw unavailable();
      if (committed) {
        try {
          await fs.lstat(pending);
        } catch (error) {
          if (error.code === 'ENOENT') return;
          throw error;
        }
        throw unavailable();
      }
    }
    await checkPointer();

    const sampleFile = path.join(root, 'eval/samples.json');
    const samples = await readBounded(sampleFile, 65536, signal);
    if (createHash('sha256').update(samples).digest('hex') !== state.inventory?.['eval/samples.json']?.sha256) throw unavailable();
    const approvedSearch = parseProtectionJson(samples).search;
    const expectedHost = expectedSearchHostname(expectedDomain);
    if (!expectedHost || approvedSearch?.query !== query
        || expectedSearchHostname(approvedSearch.expected_domain) !== expectedHost) throw unavailable();

    const binding = state.protection;
    if (typeof binding?.manifest !== 'string' || !path.isAbsolute(binding.manifest)
        || typeof binding.manifest_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(binding.manifest_sha256)
        || protectionState.manifestPath !== binding.manifest
        || protectionState.manifestDigest !== binding.manifest_sha256) throw unavailable();
    // Include the CLI round trip conservatively. A wall-clock adjustment must
    // never extend the native snapshot's remaining lifetime.
    const started = monotonicNow();
    const snapshot = await protectionState.snapshot({ signal });
    const evidence = snapshot?.public_snapshot;
    if (snapshot?.enabled !== true || !snapshot.descriptor || evidence?.release_id !== releaseId
        || !Number.isFinite(evidence.age_s) || evidence.age_s < 0 || evidence.age_s >= 60) throw unavailable();
    if (!state.protection || !['artifact_digest', 'registry_digest', 'config_digest'].every(key =>
      state.protection[key] === snapshot.descriptor[key])) throw unavailable();
    const bytes = await readBounded(path.join(transaction, 'search-evidence.json'), 1024 * 1024, signal);
    if (createHash('sha256').update(bytes).digest('hex') !== evidence.search?.quality_evidence_digest) throw unavailable();
    const record = parseProtectionJson(bytes);
    let previous = started;
    function checkAge() {
      const age = now() - Date.parse(record.checked_at);
      const current = monotonicNow();
      if (!Number.isFinite(age) || age < 0 || age >= 60000
          || !Number.isFinite(started) || !Number.isFinite(current) || current < previous
          || current - started >= 60000 - evidence.age_s * 1000) throw unavailable();
      previous = current;
    }
    checkAge();
    const payload = record.payload;
    if (record.schema !== 1 || record.release_id !== releaseId || record.artifact_digest !== evidence.artifact_digest
        || record.config_digest !== evidence.config_digest || record.checked_at !== evidence.checked_at
        || payload?.query !== query
        || payload.release_id !== releaseId || payload.backend_transactions !== 1
        || !Array.isArray(payload.results) || payload.results.length > 20
        || !Number.isFinite(record.total_ms) || record.total_ms < 0 || record.total_ms > 10000) throw unavailable();
    const summary = parseSearchProtection(payload, snapshot.descriptor);
    const search = evidence.search;
    const responsive = summary && responsiveEngineCount(summary);
    if (!summary || summary.status !== search.protection_status
        || payload.results.length !== search.result_count || responsive !== search.responsive_engine_count
        || !['passed', 'degraded'].includes(search.status)
        || search.status === 'passed' && (summary.status !== 'complete' || responsive < RELEASE_MINIMUM_ENGINES || payload.results.length === 0)) throw unavailable();
    // Restore can change the journal while leaving the transaction pointer in place.
    if (!(await readBounded(sampleFile, 65536, signal)).equals(samples)
        || !(await readBounded(stateFile, 512 * 1024, signal)).equals(stateBytes)) throw unavailable();
    await checkPointer();
    checkAge();
    signal?.throwIfAborted();
    const first = payload.telemetry?.first_valid_result_ms;
    const searchMs = payload.telemetry?.stages_ms?.search_ms;
    return { payload, total_ms: record.total_ms,
      first_valid_result_ms: Number.isFinite(first) && first >= 0 && first <= record.total_ms ? first : record.total_ms,
      ...(Number.isFinite(searchMs) && searchMs >= 0 && searchMs <= record.total_ms ? { stages_ms: { search_ms: searchMs } } : {}),
      evidence_reused: true, evidence_checked_at: evidence.checked_at, release_id: releaseId, release_search_status: search.status,
      backend_transactions: 0, original_backend_transactions: 1 };
  } catch {
    throw unavailable();
  }
}
