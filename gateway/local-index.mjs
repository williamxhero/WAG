import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { normalizeUrlForDedup } from './evidence-metadata.mjs';
import { verifiedPublisherPage } from './spec82-evidence.mjs';
import { classifyVerifiedWindow, evaluateVerifiedStatus, resolveNewsWindow } from './news-verified.mjs';

const parent = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const script = path.resolve(parent, path.basename(parent) === 'runtime' ? '..' : '.', 'scripts/spec82-index-search.py');

export function localDayRequest(input) {
  return input.time_range === 'day' && input.time_window_strict === true && input.news_render !== 'auto' &&
    [undefined, false, 'verified'].includes(input.news_mode) &&
    ['news_source', 'engines', 'categories', 'language', 'page'].every(key => input[key] === undefined) &&
    !/\b(?:site|filetype|inurl|intitle|before|after):/i.test(input.query);
}

function queryIndex(directory, query, window, signal, options) {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const grouped = process.platform !== 'win32';
    const child = spawn('python3', ['-E', '-s', '-B', '-X', 'utf8', script,
      '--database', path.join(directory, 'index.sqlite'), '--publishers', path.join(directory, 'publishers.json'),
      '--gateway', '--strict', '--limit', '20', '--window', window.window, '--now', window.evaluated_at,
      '--han-fallback', '--ascii-fallback', '--corpus-rank', '--release-lookup', '--field-fallback', ...options], {
      env: { PATH: process.env.PATH, SystemRoot: process.env.SystemRoot },
      detached: grouped, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'],
    });
    const chunks = [];
    let bytes = 0;
    const stop = () => {
      signal.removeEventListener('abort', stop);
      try {
        if (grouped && child.pid) process.kill(-child.pid, 'SIGKILL');
        else child.kill();
      } catch { /* already exited */ }
      reject(new Error('local index stopped'));
    };
    signal.addEventListener('abort', stop, { once: true });
    child.once('error', stop);
    child.stdin.once('error', stop);
    child.stdout.once('error', stop);
    child.stdout.on('data', chunk => {
      bytes += chunk.length;
      if (bytes > 512 * 1024) return stop();
      chunks.push(chunk);
    });
    child.once('close', code => {
      signal.removeEventListener('abort', stop);
      if (code !== 0) return reject(new Error('local index failed'));
      resolve(Buffer.concat(chunks).toString('utf8'));
    });
    child.stdin.end(JSON.stringify(query));
  });
}

function localResult({ url, title, content, retrieved_at, publisher, source_tier, reprint_count, publication }, window, verified, observedBy) {
  const { evidence_url, source, published_at, published_on, precision, evidence_level } = publication;
  const page = new URL(evidence_url);
  const record = { source_kind: 'page_publisher', precision, value: published_at, on: published_on };
  if (!Number.isSafeInteger(reprint_count) || reprint_count < 0 ||
      !['T1', 'T2', 'T3', 'T4', 'T5'].includes(source_tier) ||
      !['https:', 'http:'].includes(page.protocol) || page.username || page.password ||
      normalizeUrlForDedup(evidence_url) !== url || !publisher || !source ||
      !(Date.parse(retrieved_at) <= observedBy) ||
      !['E1', 'E2'].includes(evidence_level) || publication.conflict_count !== 0 ||
      publication.status !== 'verified' || classifyVerifiedWindow(record, window) !== 'verified') {
    throw new Error('invalid indexed publication');
  }
  const evidence = { ...publication, checked_at: retrieved_at };
  const result = {
    title, content, url, retrieved_at, engine: 'local_index', provider: 'local_index', providers: ['local_index'],
    source: { url, host: page.hostname, search_engine: 'local_index' },
    temporal_evidence: [{ kind: 'published_at', source, precision, value: published_at, on: published_on },
      { kind: 'retrieved_at', value: retrieved_at, source: 'gateway.clock' }],
    policy: 'spec82_page_only', state: 'verified', date_level: evidence_level,
    cluster_representative: reprint_count > 0,
    published_at, published_on, precision, time_range_status: 'within',
    spec82_evidence: { ...evidence, publisher, source_tier, reprint_count },
    ...(verified ? { news_evidence: { ...evidence, source_kind: 'page_publisher', verified_eligible: true } } : {}),
  };
  if (!verifiedPublisherPage(result)) throw new Error('inconsistent local evidence');
  return result;
}

export function createLocalIndex(evidencePolicy, directory = process.env.WAG_SEARCH_LOCAL_INDEX_DIR,
  { WAG_SEARCH_LOCAL_EXPANSION_SHA256: digest, WAG_SEARCH_LOCAL_OPENCC: convert = '0' } = process.env) {
  if ((digest !== undefined && !/^[a-f0-9]{64}$/.test(digest)) || !['0', '1'].includes(convert) ||
      (directory === undefined && (digest !== undefined || convert === '1'))) {
    throw new Error('invalid local query expansion configuration');
  }
  if (directory === undefined) return undefined;
  if (!path.isAbsolute(directory) || evidencePolicy !== 'spec82_page_only') throw new Error('invalid local index configuration');
  const options = digest === undefined ? [] : ['--expansion-sha256', digest];
  if (convert === '1') options.push('--convert-chinese');
  return async ({ input, now, signal }) => {
    const started = performance.now();
    // Historical replays use a publication window that can predate the archive.
    // The observation must still exist at request time.
    const observedBy = Date.now();
    const window = resolveNewsWindow({ now: now(), window: input.news_window });
    const verified = input.news_mode === 'verified';
    const deadline = AbortSignal.any([signal, AbortSignal.timeout(10000)]);
    try {
      const report = JSON.parse(await queryIndex(directory, input.query, window, deadline, options));
      deadline.throwIfAborted();
      if (!Array.isArray(report.results) || report.results.length > 20) throw new Error('invalid local response');
      const results = report.results.map(row => localResult(row, window, verified, observedBy));
      const response = {
        results, number_of_results: results.length, attempts: 0, stages_ms: { local_index_ms: performance.now() - started },
        time_range: 'day', time_window_strict: true, time_range_applied: true, time_range_enforced: results.length > 0,
        time_range_note: 'Local index only. No external search or page reads.',
        evidence_policy: evidencePolicy, provider_attempts: [],
      };
      if (verified) {
        const counts = evaluateVerifiedStatus(results, { min_sources: input.news_min_sources, read_attempts: 0 });
        const publishers = new Set(results.map(row => row.spec82_evidence.publisher));
        counts.distinct_publishers = publishers.size;
        if (results.length) counts.status = publishers.size >= counts.min_sources ? 'verified' : 'partial';
        const { candidate_count, stale_count, unknown_count } = report.counts;
        const truncated = candidate_count - stale_count - unknown_count - results.length;
        response.news_mode = true;
        response.news_verification = {
          ...counts, candidate_count, stale_count, unknown_count, truncated_verified_count: truncated,
          mode: 'verified', source: 'local_index', window: window.window,
          window_timezone: window.window_timezone, evaluated_at: window.evaluated_at,
          time_range_is_discovery_hint: true, render: 'never', read_failures: [], source_failures: [],
        };
      }
      return response;
    } catch {
      throw Object.assign(new Error('Local search index unavailable'), { kind: 'local_index_unavailable' });
    }
  };
}
