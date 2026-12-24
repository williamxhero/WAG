import { publisherPublicationInstant } from './evidence-metadata.mjs';
import { createHash } from 'node:crypto';

function latency(values) {
  const sorted = values.filter(value => Number.isFinite(value) && value >= 0).sort((a, b) => a - b);
  const percentile = p => sorted[Math.ceil(sorted.length * p) - 1] ?? null;
  return { latency_samples: sorted.length, p50_ms: percentile(.5), p95_ms: percentile(.95) };
}

// Official APIs expose rate limits, but their response contracts have no CAPTCHA signal.
export function summarizeProviderObservations(rows) {
  const seen = new Set();
  const groups = new Map();
  const validTime = value => typeof value === 'string' && Number.isFinite(Date.parse(value)) &&
    new Date(value).toISOString() === value;
  for (const row of rows) {
    const attempted = row.attempted_at !== null;
    const success = row.status === 'success';
    const empty = row.status === 'empty';
    if (row.schema !== 'wag.provider-observation.v1' || typeof row.observation_id !== 'string' ||
        !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(row.observation_id) ||
        seen.has(row.observation_id) || !['baidu', 'aliyun', 'tencent'].includes(row.provider) ||
        !['q008', 'q026'].includes(row.query_id) || !validTime(row.started_at) ||
        typeof row.status !== 'string' || !row.status || typeof row.response_received !== 'boolean' ||
        (row.response_received ? !Number.isSafeInteger(row.headers_ms) || row.headers_ms < 0 ||
          row.headers_ms > row.elapsed_ms : row.headers_ms !== null) ||
        !Number.isSafeInteger(row.resultcount) || row.resultcount < 0 ||
        (row.reserved_cents !== null && (!Number.isSafeInteger(row.reserved_cents) || row.reserved_cents < 0)) ||
        (attempted ? !validTime(row.attempted_at) || !Number.isSafeInteger(row.elapsed_ms) || row.elapsed_ms < 0 ||
          row.status === 'cache_hit' : row.elapsed_ms !== null || row.response_received) ||
        ((success || empty || row.status === 'rate_limited') && !row.response_received) ||
        (row.status !== 'cache_hit' && success !== (row.resultcount > 0))) {
      throw new Error('Invalid or duplicate provider observation');
    }
    seen.add(row.observation_id);
    const hour = (row.attempted_at ?? row.started_at).slice(0, 13) + ':00:00.000Z';
    const key = [hour, row.provider, row.query_id].join('/');
    if (!groups.has(key)) groups.set(key, { hour, provider: row.provider, query_id: row.query_id,
      attempted: 0, responses: 0, nonempty: 0, empty: 0, rate_limited: 0, cache_hits: 0,
      budget_denied: 0, other_not_attempted: 0, times: [], headerTimes: [] });
    const bucket = groups.get(key);
    if (!attempted) {
      if (row.status === 'cache_hit') bucket.cache_hits++;
      else if (row.status.startsWith('budget_')) bucket.budget_denied++;
      else bucket.other_not_attempted++;
      continue;
    }
    bucket.attempted++;
    bucket.times.push(row.elapsed_ms);
    if (row.response_received) { bucket.responses++; bucket.headerTimes.push(row.headers_ms); }
    if (success) bucket.nonempty++;
    if (empty) bucket.empty++;
    if (row.status === 'rate_limited') bucket.rate_limited++;
  }
  return [...groups.keys()].sort().map(key => {
    const { times, headerTimes, ...bucket } = groups.get(key);
    return { ...bucket, success_rate: bucket.attempted ? bucket.nonempty / bucket.attempted : null,
      rate_limited_rate: bucket.attempted ? bucket.rate_limited / bucket.attempted : null,
      captcha_rate: null, headers: latency(headerTimes), ...latency(times) };
  });
}

// Use only returned native engines for diversity. A responsive empty engine is not a contributor.
export function summarizeSupply(searches) {
  const groups = new Map();
  const hourly = new Map();
  for (const row of searches) {
    const params = row.params ?? {};
    const key = createHash('sha256').update(JSON.stringify(Object.entries(params).sort(([a], [b]) => a.localeCompare(b)))).digest('hex');
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
    if (!Number.isFinite(Date.parse(row.started_at))) continue;
    const hour = new Date(row.started_at).toISOString().slice(0, 13) + ':00:00.000Z';
    const protection = row.outbound_protection;
    for (const entry of protection?.engines ?? []) {
      const identity = { hour, params_sha256: key, config_digest: protection.config_digest ?? null,
        engine: entry.engine, category: entry.category };
      const id = JSON.stringify(identity);
      if (!hourly.has(id)) hourly.set(id, { ...identity, attempted: 0, nonempty: 0, empty: 0,
        captcha: 0, refused: 0, skipped: 0, unfinished: 0, not_sent: 0, attempt_unknown: 0, times: [] });
      const bucket = hourly.get(id);
      if (entry.status !== 'admitted') {
        if (['skipped', 'refused', 'unfinished'].includes(entry.status)) bucket[entry.status]++;
        continue;
      }
      if (entry.connection_attempts === 0) { bucket.not_sent++; continue; }
      if (!Number.isSafeInteger(entry.connection_attempts) || entry.connection_attempts < 0 ||
          entry.outcome === 'not_sent') { bucket.attempt_unknown++; continue; }
      bucket.attempted++;
      if (entry.outcome === 'ok' && entry.result_count > 0) bucket.nonempty++;
      if (entry.outcome === 'empty') bucket.empty++;
      if (entry.outcome === 'captcha') bucket.captcha++;
      if (Number.isFinite(entry.elapsed_s)) bucket.times.push(Math.round(entry.elapsed_s * 1000));
    }
  }
  return {
    queries: Array.from(groups, ([params_sha256, rows]) => {
      const successful = rows.filter(row => !row.error_kind && row.query_echo_ok === true);
      const multi = successful.filter(row => new Set((row.results ?? [])
        .filter(item => !item.provider || item.provider === 'searxng')
        .map(item => item.engine).filter(Boolean)).size >= 2).length;
      return { params_sha256, calls: rows.length, failures: rows.length - successful.length,
        failure_rate: 1 - successful.length / rows.length,
        zero_results: successful.filter(row => !row.results?.length).length,
        multi_engine_rate: multi / rows.length, ...latency(rows.map(row => row.elapsed_ms)) };
    }),
    hourly: [...hourly.values()].sort((a, b) => a.hour.localeCompare(b.hour)).map(({ times, ...bucket }) => ({
      ...bucket, success_rate: bucket.attempted ? bucket.nonempty / bucket.attempted : null,
      captcha_rate: bucket.attempted ? bucket.captcha / bucket.attempted : null, ...latency(times),
    })),
  };
}

// Independent news-quality acceptance for WAG search.
//
// This module is deliberately *separate* from the native evidence-availability gate
// (`evidence-live-smoke.mjs`): the native gate proves that retrieval metadata exists, while this gate
// judges the fixed candidate set on two independent axes — manual relevance and verifiable freshness.
// Relevance labels are human annotations used offline only; they are never promoted into an online
// automatic relevance judgment, and the denominator is always every fixed candidate (failures are
// listed, never skipped to make a count look complete).
//
// A candidate with no read record at all is `unread` (for example one the probe left out of a bounded
// `PROBE_MAX_READS` budget), and is reported distinctly from `read_failure` (a read that was actually
// attempted and failed). An unread page is never judged to be date-less: its time stays `unverified`.

const CANDIDATE_CATEGORIES = ['unread', 'read_failure', 'unknown', 'stale', 'both_satisfied', 'irrelevant'];

function windowBounds(window) {
  const start = Date.parse(window?.start);
  const end = Date.parse(window?.end);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return null;
  return { start, end };
}

// Freshness verdict for one read record against an explicit window. Only a publisher-sourced instant
// inside [start, end] is `within`; a timestamp after the window end (future / clock skew) is
// `unverified`, never silently fresh; URL-inferred, timezone-less and date-only evidence stays
// `unverified`; anything before the window is `outside`.
export function classifySubmissionTime(record, bounds) {
  const range = bounds && Number.isFinite(bounds.start) && Number.isFinite(bounds.end) ? bounds : null;
  if (!range) return 'unverified';
  const instant = publisherPublicationInstant(record);
  if (instant === null) return 'unverified';
  if (instant > range.end) return 'unverified';
  if (instant < range.start) return 'outside';
  return 'within';
}

function primaryCategory({ readOk, readFailed, timeStatus, relevant }) {
  // No read record at all is `unread` — a bounded read budget is never reported as a page without a
  // date, and never silently counted as a failure that was attempted.
  if (!readOk && !readFailed) return 'unread';
  if (!readOk) return 'read_failure';
  // A manually labelled relevance negative fails on subject matter regardless of any timestamp, so it
  // is reported as irrelevant rather than folded into the time buckets.
  if (!relevant) return 'irrelevant';
  if (timeStatus === 'unverified') return 'unknown';
  if (timeStatus === 'outside') return 'stale';
  return 'both_satisfied';
}

function evaluateGate(report, require) {
  const maxReadFailure = Number.isFinite(require?.maxReadFailure) ? require.maxReadFailure : 0;
  const maxUnknown = Number.isFinite(require?.maxUnknown) ? require.maxUnknown : Infinity;
  const maxUnread = Number.isFinite(require?.maxUnread) ? require.maxUnread : Infinity;
  const minBothSatisfied = Number.isFinite(require?.minBothSatisfied) ? require.minBothSatisfied : 1;
  const reasons = [];
  if (report.denominator === 0) reasons.push('no candidates were evaluated');
  if (report.read_failure > maxReadFailure) reasons.push(`${report.read_failure} read failure(s) exceed the allowed ${maxReadFailure}`);
  if (report.unknown > maxUnknown) reasons.push(`${report.unknown} candidate(s) have unverified time, exceeding the allowed ${maxUnknown}`);
  if (report.unread > maxUnread) reasons.push(`${report.unread} candidate(s) were not read, exceeding the allowed ${maxUnread}`);
  if (report.both_satisfied < minBothSatisfied) reasons.push(`${report.both_satisfied} both-satisfied candidate(s) are below the required ${minBothSatisfied}`);
  return { passed: reasons.length === 0, reasons, thresholds: { maxReadFailure, maxUnknown, maxUnread, minBothSatisfied } };
}

export function evaluateNewsQuality(evaluation = {}) {
  const candidates = Array.isArray(evaluation.candidates) ? evaluation.candidates : [];
  const reads = evaluation.reads && typeof evaluation.reads === 'object' ? evaluation.reads : {};
  const bounds = windowBounds(evaluation.window);
  const entries = candidates.map(candidate => {
    const url = candidate?.url ?? '';
    const label = candidate?.label ?? 'unknown';
    const relevant = label === 'relevant';
    const read = reads[url];
    const hasRead = Boolean(read) && typeof read === 'object';
    const readOk = hasRead && read.ok === true;
    const readFailed = hasRead && read.ok !== true;
    const readStatus = readOk ? 'ok' : readFailed ? 'failed' : 'unread';
    const timeStatus = readOk ? classifySubmissionTime(read, bounds) : 'unverified';
    const category = primaryCategory({ readOk, readFailed, timeStatus, relevant });
    return {
      url,
      label,
      relevant,
      category,
      read_status: readStatus,
      time_status: timeStatus,
      published_at: readOk ? read.published_at ?? null : null,
      published_on: readOk ? read.published_on ?? null : null,
      precision: readOk ? read.precision ?? null : null,
      // The complete raw MCP read payload is preserved per candidate so the final report can be
      // audited directly, without a separate capture step. A failed read keeps its raw error payload;
      // an unread candidate (left out of the bounded budget) has none.
      raw: hasRead ? read?.raw ?? null : null,
      error: readOk
        ? null
        : readFailed
          ? read?.error ?? 'read unsuccessful'
          : 'not read (bounded PROBE_MAX_READS budget); page date not judged',
    };
  });

  const countCategory = name => entries.filter(entry => entry.category === name).length;
  const countPrecision = name => entries.filter(entry => entry.read_status === 'ok' && (entry.precision ?? null) === name).length;
  const report = {
    query: evaluation.query ?? null,
    language: evaluation.language ?? null,
    time_range: evaluation.time_range ?? null,
    window: bounds ? { start: new Date(bounds.start).toISOString(), end: new Date(bounds.end).toISOString() } : evaluation.window ?? null,
    // The denominator is every fixed candidate, so failures can never be hidden by counting only hits.
    denominator: entries.length,
    relevant: entries.filter(entry => entry.relevant).length,
    read_ok: entries.filter(entry => entry.read_status === 'ok').length,
    time_verified: entries.filter(entry => entry.time_status === 'within').length,
    both_satisfied: countCategory('both_satisfied'),
    irrelevant: countCategory('irrelevant'),
    stale: countCategory('stale'),
    unknown: countCategory('unknown'),
    read_failure: countCategory('read_failure'),
    unread: countCategory('unread'),
    // Publisher-instant precision actually proven by successful reads (instant/day/month/none).
    time_precision: { instant: countPrecision('instant'), day: countPrecision('day'), month: countPrecision('month'), none: countPrecision(null) },
    categories: CANDIDATE_CATEGORIES,
    entries,
  };
  report.failures = entries
    .filter(entry => entry.category === 'read_failure' || entry.category === 'unknown' || entry.category === 'unread')
    .map(entry => ({ url: entry.url, category: entry.category, error: entry.error ?? null }));
  report.gate = evaluateGate(report, evaluation.require ?? {});
  return report;
}
