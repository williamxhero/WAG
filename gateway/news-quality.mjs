import { publisherPublicationInstant } from './evidence-metadata.mjs';
import { verifiedPublisherPage } from './spec82-evidence.mjs';
import { isNativeRefusalReason, parseSearchProtection } from './outbound-protection.mjs';
import { createHash } from 'node:crypto';
import { inconsistentEnginePool } from './probe-response.mjs';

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
    const dates = row.e4counts;
    if (dates !== undefined && (!success || !dates || Object.keys(dates).length !== 2 ||
        !Number.isSafeInteger(dates.claimed) || dates.claimed < 0 ||
        !Number.isSafeInteger(dates.unknown) || dates.unknown < 0 ||
        dates.claimed + dates.unknown !== row.resultcount)) {
      throw new Error('Invalid provider date counts');
    }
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
    if (dates) {
      const totals = bucket.e4counts ??= { observations: 0, claimed: 0, unknown: 0 };
      totals.observations++;
      totals.claimed += dates.claimed;
      totals.unknown += dates.unknown;
    }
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

function instant(value) {
  return typeof value === 'string' && Number.isFinite(Date.parse(value))
    && new Date(value).toISOString() === value;
}

// Only an explicit plan establishes the denominator, including completely absent sources.
export function hourlyCoverage(hourly, plan, providerMode) {
  const aligned = value => instant(value) && /^\d{4}-.*T\d\d:00:00\.000Z$/.test(value);
  if (!aligned(plan?.start) || !aligned(plan.end) || plan.end <= plan.start ||
      !Array.isArray(plan.series) || !plan.series.length) throw new Error('Invalid hourly coverage window');
  const fields = providerMode ? ['provider', 'query_id'] :
    ['engine', 'category', 'params_sha256', 'config_digest', 'registry_digest', 'artifact_digest'];
  const key = row => JSON.stringify(fields.map(field => row[field]));
  const groups = new Map();
  for (const series of plan.series) {
    if (!series || Object.keys(series).length !== fields.length ||
        !fields.every(field => typeof series[field] === 'string' && series[field].trim()) ||
        (providerMode ? !['baidu', 'aliyun', 'tencent'].includes(series.provider) ||
          !['q008', 'q026'].includes(series.query_id) :
          !fields.slice(2).every(field => /^[a-f0-9]{64}$/.test(series[field]))) ||
        groups.has(key(series))) throw new Error('Invalid or duplicate hourly series');
    groups.set(key(series), []);
  }
  let excluded = 0;
  for (const bucket of hourly) {
    const group = groups.get(key(bucket));
    if (!group || bucket.hour < plan.start || bucket.hour >= plan.end) { excluded++; continue; }
    group.push(bucket);
  }
  const hours = (Date.parse(plan.end) - Date.parse(plan.start)) / 3600000;
  return { start: plan.start, end: plan.end, expected_hours_per_series: hours, excluded_buckets: excluded,
    series: plan.series.map(series => {
      const buckets = groups.get(key(series)).sort((a, b) => a.hour.localeCompare(b.hour));
      const missing = [];
      let next = plan.start;
      let attempted = 0;
      for (const bucket of buckets) {
        if (next < bucket.hour) missing.push({ start: next, end: bucket.hour });
        next = new Date(Date.parse(bucket.hour) + 3600000).toISOString();
        if (bucket.attempted > 0) attempted++;
      }
      if (next < plan.end) missing.push({ start: next, end: plan.end });
      return { ...series, attempted_hours: attempted, no_confirmed_attempt_hours: buckets.length - attempted,
        missing_hours: hours - buckets.length, missing, hourly: buckets };
    }) };
}

export function hasPublisherInstant(result) {
  const proof = result.spec82_evidence;
  if (result.policy === 'spec82_page_only' || proof) {
    return result.precision === 'instant' && instant(result.published_at)
      && result.published_on === result.published_at.slice(0, 10) && verifiedPublisherPage(result) !== null;
  }
  return hasTimeSource(result, 'html.');
}

function hasTimeSource(result, prefix) {
  return Array.isArray(result.temporal_evidence) && result.temporal_evidence.some(item =>
    item?.kind === 'published_at' && typeof item.source === 'string' && item.source.startsWith(prefix)
    && instant(item.value));
}

export function hasSearchInstant(result) {
  return hasTimeSource(result, 'searxng.result.');
}

function nativeEngines(row) {
  if (row.params?.time_range === 'day' && (row.time_range !== 'day' || row.time_range_applied !== true)) return new Set();
  return new Set((row.results ?? []).filter(item => !item.provider || item.provider === 'searxng')
    .map(item => item.engine).filter(name => typeof name === 'string' && name.trim()).map(name => name.trim()));
}

function successfulSearch(row) {
  return !row.error_kind && row.query_echo_ok === true && Array.isArray(row.results)
    && !['refused', 'unfinished'].includes(row.outbound_protection?.status);
}

// A reused connection can carry HTTP traffic without a new TCP attempt.
// Older captures may only have the connection counter.
function dispatchState(entry) {
  const { connection_attempts: tcp, http_attempts: http } = entry;
  if (entry.outcome === 'not_sent') {
    return tcp === 0 && (http == null || http === 0) ? 'not_sent' : 'attempt_unknown';
  }
  if (Number.isSafeInteger(tcp) && tcp > 0) return 'attempted';
  if (Number.isSafeInteger(http) && http > 0) return 'attempted';
  return tcp === 0 && http === 0 ? 'not_sent' : 'attempt_unknown';
}

// Historical reports predate HTTP counters. Keep their observed responses,
// but never use that fallback for a versioned capture or an explicit zero.
function responseState(entry, protection) {
  if (!['ok', 'empty'].includes(entry.outcome)) return null;
  if (entry.deadline_exceeded === true) return 'late';
  const http = entry.http_attempts;
  const current = protection.version !== undefined || protection.contract !== undefined;
  if ((current || http !== undefined) && (!Number.isSafeInteger(http) || http <= 0)) return 'unconfirmed';
  if (current && (protection.version !== 2 || protection.contract !== 'wag.outbound.v2'
      || protection.enabled !== true || entry.deadline_exceeded !== false
      || !Number.isSafeInteger(entry.reservations) || entry.reservations < http)) return 'unconfirmed';
  if (entry.outcome === 'empty') return entry.result_count === 0 ? 'empty' : 'unconfirmed';
  return Number.isSafeInteger(entry.result_count) && entry.result_count > 0 ? 'nonempty' : 'unconfirmed';
}

// Classify a lack of returned native results independently from any API fallback.
function nativeOutcome(row) {
  const protection = row.outbound_protection;
  if (protection?.status === 'unfinished') return 'unfinished';
  if (protection?.status === 'refused' || row.error_kind === 'outbound_protection_refused' && !protection) return 'refused';
  if (successfulSearch(row) && row.params?.time_range === 'day') {
    if (row.time_range_applied === false) return 'relaxed_window';
    if (row.time_range !== 'day' || row.time_range_applied !== true) return 'unknown';
  }
  if (successfulSearch(row) && nativeEngines(row).size) return 'returned';
  const admitted = (protection?.engines ?? []).filter(e => e.status === 'admitted');
  if (!admitted.length) return 'unknown';
  const sent = admitted.filter(e => dispatchState(e) === 'attempted');
  if (sent.some(e => responseState(e, protection) === 'nonempty')) return 'not_returned';
  if (admitted.every(e => dispatchState(e) === 'not_sent')) return 'not_sent';
  if (sent.length !== admitted.length) return 'unknown';
  if (sent.every(e => responseState(e, protection) === 'empty') && protection.status === 'complete') return 'empty';
  if (sent.every(e => ['timeout', 'error', 'access_denied', 'captcha', 'rate_limited', 'parser_error',
    'challenge_unknown', 'response_limit', 'redirect_refused', 'protocol_retry_refused',
    'runtime_error'].includes(e.outcome))) return 'failed';
  return 'unknown';
}

// Saved reports can contain useful partial hits. Only a complete response
// with matching native production evidence contributes to the targets.
function confirmedProducerCount(row) {
  if (!successfulSearch(row) || row.degraded === true || row.retryable === false || inconsistentEnginePool(row)) return 0;
  let summary;
  try { summary = parseSearchProtection(row); }
  catch { return 0; }
  if (summary?.status !== 'complete') return 0;
  const returned = nativeEngines(row);
  // HTTP can reuse a socket. A new connection alone cannot prove delivery.
  return new Set(summary.engines.filter(entry => entry.status === 'admitted'
    && responseState(entry, summary) === 'nonempty' && returned.has(entry.engine))
    .map(entry => entry.engine)).size;
}

// Numerical comparisons only. Order, sampling policy and cooldown evidence need independent review.
function supplyTargets(rows, timed) {
  const params = rows[0].params ?? {};
  const calls = rows.length;
  const language = { 'zh-CN': 'zh', zh: 'zh', en: 'en', 'en-US': 'en' }[params.language];
  const category = params.categories ?? 'general';
  const day = params.time_range === 'day';
  if (!['zh', 'en'].includes(language) || !['general', 'news'].includes(category)
      || (category === 'news' && (!day || language !== 'zh'))
      || (!day && params.time_range !== undefined) || typeof params.query !== 'string' || !params.query.trim()) return null;
  const zeroPercent = day ? 20 : language === 'zh' ? 5 : 10;
  const multiPercent = day ? 50 : 80;
  const counts = rows.map(confirmedProducerCount);
  const missing = counts.filter(count => count === 0).length;
  const multi = counts.filter(count => count >= 2).length;
  return { query_class: [language, category, ...(day ? ['day'] : [])].join('_'),
    confirmed_native_calls: calls - missing, multi_engine_calls: multi,
    minimum_calls: 20, remaining_calls: Math.max(0, 20 - calls),
    without_native_below_percent: zeroPercent, multi_engine_min_percent: multiPercent, p95_limit_ms: 4000,
    without_native_below_target: calls >= 20 ? missing * 100 < calls * zeroPercent : null,
    multi_engine_at_target: calls >= 20 ? multi * 100 >= calls * multiPercent : null,
    latency_at_target: calls >= 20 && timed.latency_samples === calls ? timed.p95_ms <= 4000 : null };
}

// Compare selection to the matching native attempt, never to a later cooldown
// snapshot. A failure can start a new cooldown during the request itself.
function cooldownAudit(rows) {
  const audit = { pool_calls: 0, cooling_slots: 0, selected_while_cooling: 0,
    http_observed: 0, zero_http_attempts: 0, http_unconfirmed: 0,
    connection_observed: 0, zero_connections: 0, absent_from_complete_summary: 0, unconfirmed: 0 };
  for (const row of rows) {
    const pool = row.engine_pool;
    if (pool?.source !== 'config' || !Array.isArray(pool.engines) || !Array.isArray(pool.cooling)) continue;
    audit.pool_calls++;
    const native = row.outbound_protection;
    for (const engine of new Set(pool.cooling)) {
      if (typeof engine !== 'string' || !engine.trim()) continue;
      audit.cooling_slots++;
      if (pool.engines.includes(engine)) audit.selected_while_cooling++;
      const matches = Array.isArray(native?.engines) ? native.engines.filter(e => e.engine === engine) : [];
      // Count each cooling engine once. A reused socket can carry traffic even
      // when the native connection counter is zero. Legacy rows lack HTTP counts.
      if (matches.some(e => Number.isSafeInteger(e.http_attempts) && e.http_attempts > 0)) {
        audit.http_observed++;
      } else if (native?.status === 'complete' && matches.length && matches.every(e => e.http_attempts === 0)) {
        audit.zero_http_attempts++;
      } else audit.http_unconfirmed++;
      if (matches.some(e => Number.isSafeInteger(e.connection_attempts) && e.connection_attempts > 0)) {
        audit.connection_observed++;
      } else if (native?.status === 'complete' && Array.isArray(native.engines)
          && native.engines.length && matches.every(e => e.connection_attempts === 0)
          && native.engines.every(e => typeof e.engine === 'string' && e.engine.trim())) {
        if (matches.length) audit.zero_connections++;
        else audit.absent_from_complete_summary++;
      } else audit.unconfirmed++;
    }
  }
  return audit;
}

// Compare titles within each response. Repeating a fixed query in a later
// sample must not count as a duplicate. Equal titles do not prove syndication.
function titleOverlap(rows) {
  const totals = { attributed_titles: 0, distinct_titles: 0, cross_engine_titles: 0, within_engine_repeats: 0 };
  for (const row of rows) {
    const titles = new Map();
    for (const item of row.results) {
      if (item.provider && item.provider !== 'searxng') continue;
      if (typeof item.engine !== 'string' || typeof item.title !== 'string') continue;
      const engine = item.engine.trim();
      const title = item.title.normalize('NFC').trim().replace(/\s+/gu, ' ');
      if (!engine || !title) continue;
      totals.attributed_titles++;
      if (!titles.has(title)) titles.set(title, new Set());
      const engines = titles.get(title);
      if (engines.has(engine)) totals.within_engine_repeats++;
      engines.add(engine);
    }
    totals.distinct_titles += titles.size;
    for (const engines of titles.values()) if (engines.size > 1) totals.cross_engine_titles++;
  }
  return totals;
}

function supplyWindow(rows, identity) {
  const outcomes = {};
  const successful = rows.filter(successfulSearch);
  const results = successful.flatMap(row => row.results);
  const timed = latency(rows.map(row => row.elapsed_ms));
  const multi = successful.filter(row => nativeEngines(row).size >= 2).length;
  for (const row of rows) {
    const outcome = nativeOutcome(row);
    outcomes[outcome] = (outcomes[outcome] ?? 0) + 1;
  }
  const calls = rows.length;
  const missing = calls - (outcomes.returned ?? 0);
  const published = results.filter(r => instant(r.published_at)).length;
  const publisher = results.filter(hasPublisherInstant).length;
  return { ...identity, calls, successful: successful.length, native_outcomes: outcomes,
    cooldown_audit: cooldownAudit(rows),
    title_overlap: titleOverlap(successful),
    partial_calls: rows.filter(row => row.outbound_protection?.status === 'partial').length,
    search_metadata_instants: results.filter(hasSearchInstant).length,
    spec74_comparison: supplyTargets(rows, timed),
    without_native_results: missing, without_native_rate: missing / calls, multi_engine_rate: multi / calls,
    ...timed, results: results.length, published_at: published, publisher_instants: publisher,
    published_at_rate: results.length ? published / results.length : null,
    publisher_instant_rate: results.length ? publisher / results.length : null };
}

// Reports can be supplied in any order. Check all recorded intervals together,
// including failures and calls in other parameter or artifact groups.
function serialSampling(searches) {
  const intervals = [];
  for (const { started_at, finished_at, elapsed_ms } of searches) {
    if (!instant(started_at) || !instant(finished_at) || !Number.isFinite(elapsed_ms) || elapsed_ms < 0) continue;
    const start = Date.parse(started_at);
    const end = Date.parse(finished_at);
    // The wall clock is truncated to milliseconds, the monotonic duration rounded.
    if (end <= start || Math.abs(end - start - elapsed_ms) > 1) continue;
    intervals.push({ start, end });
  }
  intervals.sort((a, b) => a.start - b.start);
  let latestEnd = -Infinity;
  let overlaps = 0;
  for (const { start, end } of intervals) {
    if (start < latestEnd) overlaps++;
    latestEnd = Math.max(latestEnd, end);
  }
  const unknown = searches.length - intervals.length;
  return { calls: searches.length, unknown_intervals: unknown, overlapping_starts: overlaps,
    serial: overlaps ? false : unknown || !intervals.length ? null : true };
}

// Use only returned native engines for diversity. A responsive empty engine is not a contributor.
export function summarizeSupply(searches) {
  const groups = new Map();
  const hourly = new Map();
  const windows = new Map();
  for (const row of searches) {
    const params = row.params ?? {};
    const key = createHash('sha256').update(JSON.stringify(Object.entries(params).sort(([a], [b]) => a.localeCompare(b)))).digest('hex');
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
    const identity = { params_sha256: key, config_digest: row.outbound_protection?.config_digest ?? null,
      registry_digest: row.outbound_protection?.registry_digest ?? null,
      artifact_digest: row.outbound_protection?.artifact_digest ?? null };
    const windowKey = JSON.stringify(identity);
    if (!windows.has(windowKey)) windows.set(windowKey, { identity, rows: [] });
    windows.get(windowKey).rows.push(row);
    if (!Number.isFinite(Date.parse(row.started_at))) continue;
    const hour = new Date(row.started_at).toISOString().slice(0, 13) + ':00:00.000Z';
    const protection = row.outbound_protection;
    for (const entry of protection?.engines ?? []) {
      const identity = { hour, params_sha256: key, config_digest: protection.config_digest ?? null,
        registry_digest: protection.registry_digest ?? null, artifact_digest: protection.artifact_digest ?? null,
        engine: entry.engine, category: entry.category };
      const id = JSON.stringify(identity);
      if (!hourly.has(id)) hourly.set(id, { ...identity, attempted: 0, nonempty: 0, empty: 0,
        late: 0, unconfirmed: 0, captcha: 0, refused: 0, refusal_reasons: {}, skipped: 0, unfinished: 0,
        timeouts: { before_http: 0, http_attempted: 0, unknown: 0 },
        http_without_new_connection: 0, not_sent: 0, attempt_unknown: 0, times: [] });
      const bucket = hourly.get(id);
      if (entry.status !== 'admitted') {
        if (['skipped', 'refused', 'unfinished'].includes(entry.status)) bucket[entry.status]++;
        if (entry.status === 'refused') {
          // Archived probes may predate the native contract. Never project arbitrary reason text.
          const reason = isNativeRefusalReason(entry.reason) ? entry.reason : 'unknown';
          bucket.refusal_reasons[reason] = (bucket.refusal_reasons[reason] ?? 0) + 1;
        }
        continue;
      }
      const state = dispatchState(entry);
      bucket[state]++;
      // A connection reservation alone cannot distinguish TCP from TLS.
      // Legacy captures without HTTP accounting must stay unclassified.
      if (entry.outcome === 'timeout') {
        const http = entry.http_attempts;
        if (http === 0) bucket.timeouts.before_http++;
        else if (Number.isSafeInteger(http) && http > 0) bucket.timeouts.http_attempted++;
        else bucket.timeouts.unknown++;
      }
      if (state !== 'attempted') continue;
      if (entry.connection_attempts === 0) bucket.http_without_new_connection++;
      const response = responseState(entry, protection);
      if (response) bucket[response]++;
      if (entry.outcome === 'captcha') bucket.captcha++;
      if (Number.isFinite(entry.elapsed_s)) bucket.times.push(Math.round(entry.elapsed_s * 1000));
    }
  }
  return {
    serial_sampling: serialSampling(searches),
    queries: Array.from(groups, ([params_sha256, rows]) => {
      const successful = rows.filter(successfulSearch);
      const multi = successful.filter(row => nativeEngines(row).size >= 2).length;
      return { params_sha256, calls: rows.length, failures: rows.length - successful.length,
        failure_rate: 1 - successful.length / rows.length,
        zero_results: successful.filter(row => !row.results?.length).length,
        multi_engine_rate: multi / rows.length, ...latency(rows.map(row => row.elapsed_ms)) };
    }),
    native_supply: Array.from(windows.values(), ({ rows, identity }) => supplyWindow(rows, identity)),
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
