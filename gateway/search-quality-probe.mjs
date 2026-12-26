import fs from 'node:fs';
import path from 'node:path';
import { isDeepStrictEqual } from 'node:util';
import { pathToFileURL } from 'node:url';
import { stopsProviderBatch } from './provider-contract.mjs';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { evaluateNewsQuality, hasPublisherInstant, hourlyCoverage, summarizeSupply, summarizeProviderObservations } from './news-quality.mjs';
import { failureClasses } from './engine-health.mjs';
import { parseProtectionJson, parseSearchProtection } from './outbound-protection.mjs';

// Read-only online probe for search temporal evidence (goal 3, SPEC issue #65) plus a bounded,
// candidate-driven quality verification layer (SPEC issue #67).
//
// It records *complete* evidence per result — `temporal_evidence`, `published_on`, `precision`,
// `engine`, the exact request parameters, `trace_id` and the UTF-8 query echo — instead of only
// `published_at`. It performs a small, fixed set of queries and reads at most PROBE_MAX_READS pages
// (0 by default) so it never adds a default public-network load. This is a probe, not a gate: the
// native availability gate stays in `evidence-live-smoke.mjs` and its verdict is unchanged.
//
// CLI
// ---
// Required: GATEWAY_TOKEN (>= 32 chars) and a reachable gateway. Optional:
//   GATEWAY_EVAL_URL      MCP endpoint   (default http://yosef-server:8930/mcp)
//   PROBE_QUERIES         JSON array of fixed web_search args (search mode)
//   PROBE_CANDIDATES      path to a fixed candidate fixture (candidate mode, see below)
//   PROBE_MAX_READS       bounded read budget (default 0; serial; recommended 6)
//   PROBE_READ_TIMEOUT_MS per-read timeout in ms (default 20000)
//   PROBE_WINDOW_START / PROBE_WINDOW_END  explicit freshness window (ISO-8601)
//   PROBE_OUTPUT          output path (default ./wag-search-quality-probe.json)
//
// Candidate mode (`PROBE_CANDIDATES=gateway/fixtures/search-quality-candidates.json`):
//   node gateway/search-quality-probe.mjs
//   Reads at most PROBE_MAX_READS of the fixed candidates (serially, each with a bounded timeout),
//   preserves the complete raw MCP read payload per candidate, and emits a complete quality report
//   whose denominator is every fixed candidate. Candidates left out of the budget are recorded as
//   `unread` — never judged to be date-less, and never dropped from the denominator. This measures
//   the fixed set; it does not by itself improve engine relevance.

// A UTF-8 request must come back byte-for-byte; a mangled echo (e.g. a mis-encoded CJK query)
// invalidates the batch as quality evidence, so the mismatch is recorded rather than ignored.
export function checkUtf8Echo(requested, echoed) {
  return typeof requested === 'string' && typeof echoed === 'string' && requested === echoed;
}

function projectResult(result) {
  return {
    title: result?.title ?? null,
    url: result?.url ?? null,
    engine: result?.engine ?? null,
    provider: result?.provider ?? null,
    providers: result?.providers ?? null,
    date_level: result?.date_level ?? null,
    state: result?.state ?? null,
    cluster_representative: result?.cluster_representative ?? null,
    policy: result?.policy ?? null,
    spec82_evidence: result?.spec82_evidence ?? null,
    // Preserve absence separately from an explicitly invalid publisher claim.
    ...Object.fromEntries(['news_evidence', 'time_range_status', 'source', 'final_url']
      .filter(key => Object.hasOwn(result ?? {}, key)).map(key => [key, result[key]])),
    category: result?.category ?? null,
    published_at: result?.published_at ?? null,
    published_on: result?.published_on ?? null,
    precision: result?.precision ?? null,
    retrieved_at: result?.retrieved_at ?? null,
    temporal_evidence: Array.isArray(result?.temporal_evidence) ? result.temporal_evidence : [],
  };
}

export function buildSearchEvidenceRecord({ traceId, params, response }) {
  const failures = { ...response?.failure_classes };
  for (const [kind, count] of Object.entries(failureClasses(response?.unresponsive_engines))) {
    failures[kind] = Math.max(Number.isSafeInteger(failures[kind]) ? failures[kind] : 0, count);
  }
  return {
    trace_id: traceId ?? response?.trace_id ?? null,
    params: { ...params },
    query: response?.query ?? null,
    query_echo_ok: checkUtf8Echo(params?.query, response?.query),
    number_of_results: response?.number_of_results ?? null,
    time_range: response?.time_range ?? null,
    time_range_applied: response?.time_range_applied ?? null,
    time_range_enforced: response?.time_range_enforced ?? null,
    time_range_note: response?.time_range_note ?? null,
    time_window_strict: response?.time_window_strict ?? null,
    filtered_out: response?.filtered_out ?? null,
    filtered_reasons: response?.filtered_reasons ?? null,
    unresponsive_engines: response?.unresponsive_engines ?? null,
    failure_classes: failures,
    ...(response?.engine_pool?.source === 'config' && Array.isArray(response.engine_pool.engines)
      ? { engine_pool: { source: 'config', layer: response.engine_pool.layer, engines: response.engine_pool.engines,
          cooling: response.engine_pool.cooling ?? [] } } : {}),
    evidence_policy: response?.evidence_policy ?? null,
    news_verification: response?.news_verification ?? null,
    provider_attempts: response?.provider_attempts?.map(({ provider, status }) => ({ provider, status })) ?? null,
    outbound_protection: response?.outbound_protection ?? null,
    error_kind: response?.error?.kind ?? null,
    ...(response?.degraded === true ? { degraded: true } : {}),
    ...(response?.retryable === false ? { retryable: false } : {}),
    results: (Array.isArray(response?.results) ? response.results : []).map(projectResult),
  };
}

export function buildReadEvidenceRecord({ traceId, url, response }) {
  return {
    trace_id: traceId ?? response?.trace_id ?? null,
    url,
    query_echo_ok: true,
    ok: true,
    published_at: response?.published_at ?? null,
    published_on: response?.published_on ?? null,
    precision: response?.precision ?? null,
    retrieved_at: response?.retrieved_at ?? null,
    source: response?.source ?? null,
    temporal_evidence: Array.isArray(response?.temporal_evidence) ? response.temporal_evidence : [],
  };
}

// A bounded read budget must stay small: the probe is a diagnostic, not a crawler. Even a mis-set
// PROBE_MAX_READS can never trigger a large public-network batch.
export const PROBE_READ_HARD_CAP = 12;

// Decide which fixed candidates to read under the bounded budget. Reading is serial and capped at
// `hardCap`; every candidate beyond the budget (or with a non-http URL, or a duplicate) is returned as
// `unread` so the caller keeps the full denominator instead of silently trimming the set.
export function selectCandidateReads(candidates = [], maxReads = 0, hardCap = PROBE_READ_HARD_CAP) {
  const requested = Number.isFinite(maxReads) ? Math.floor(maxReads) : 0;
  const budget = Math.max(0, Math.min(requested, Number.isFinite(hardCap) ? hardCap : PROBE_READ_HARD_CAP));
  const seen = new Set();
  const toRead = [];
  const unread = [];
  for (const candidate of Array.isArray(candidates) ? candidates : []) {
    const url = typeof candidate?.url === 'string' ? candidate.url : '';
    if (!/^https?:\/\//.test(url) || seen.has(url) || toRead.length >= budget) { unread.push(candidate); continue; }
    seen.add(url);
    toRead.push(candidate);
  }
  return { budget, planned: toRead.length, toRead, unread };
}

// The bounded read budget is shared, never doubled: in candidate mode the reads go to the fixed
// candidates only, so the search-derived reads are skipped there — a candidate run must never spend
// `PROBE_MAX_READS` once on search results and again on candidates. A budget of 0 reads nothing; the
// result is de-duplicated and clamped to the same hard cap.
export function planSearchReadUrls({ results = [], maxReads = 0, candidateMode = false, hardCap = PROBE_READ_HARD_CAP }) {
  if (candidateMode) return [];
  if (!Number.isFinite(maxReads) || maxReads <= 0) return [];
  const urls = results.flatMap(search => (search.results ?? []).map(result => result.url)).filter(url => /^https?:\/\//.test(url ?? ''));
  return [...new Set(urls)].slice(0, Math.min(maxReads, Number.isFinite(hardCap) ? hardCap : PROBE_READ_HARD_CAP));
}

// Renderers may omit the status, but any reported statuses must agree.
function invalidStatus(response) {
  const codes = ['http_status', 'status'].filter(key => Object.hasOwn(response ?? {}, key)).map(key => response[key]);
  return codes.some(code => !Number.isInteger(code) || code < 100 || code > 599 || code !== codes[0]);
}

const stopReasons = new Set(['outbound_protection_refused', 'rate_limited', 'upstream_rate_limited',
  'token_rate_limit', 'captcha', 'lock_busy', 'challenge_unknown']);

function stopSignal(raw) {
  return raw?.retryable === false || invalidStatus(raw) || (raw?.http_status ?? raw?.status) === 429 ||
    (raw?.outbound_protection != null && raw.outbound_protection.status !== 'complete') ||
    stopReasons.has(raw?.error?.kind) || stopReasons.has(raw?.blocked_reason) || stopReasons.has(raw?.reason);
}

function readFailureDetail(response, isError) {
  const status = response?.http_status ?? response?.status ?? null;
  const failed = isError === true || response?.error != null || response?.blocked_reason != null ||
    stopSignal(response) || (status != null && (status < 200 || status >= 300)) ||
    typeof response?.markdown !== 'string' || !response.markdown.trim();
  if (!failed) return null;
  const parts = [response?.error?.message ?? response?.error?.kind ?? (isError ? 'MCP tool reported an error' : 'read unsuccessful')];
  if (invalidStatus(response)) parts.push('invalid HTTP status');
  else if (status != null) parts.push(`http_status=${status}`);
  if (response?.blocked_reason) parts.push(`blocked_reason=${response.blocked_reason}`);
  return parts.join(' ');
}

export function buildCandidateReadRecord({ candidate, url, response, error, isError = false }) {
  const target = url ?? candidate?.url ?? null;
  const label = candidate?.label ?? null;
  if (error) {
    return {
      url: target,
      label,
      read_status: 'read_failure',
      ok: false,
      error: String(error?.message ?? error).slice(0, 200),
      ...(response !== undefined ? { raw: response ?? null } : {}),
    };
  }
  const failure = readFailureDetail(response, isError);
  if (failure) {
    return {
      url: target,
      label,
      read_status: 'read_failure',
      ok: false,
      error: failure.slice(0, 200),
      raw: response ?? null,
    };
  }
  return {
    url: target,
    label,
    read_status: 'read_ok',
    ok: true,
    published_at: response?.published_at ?? null,
    published_on: response?.published_on ?? null,
    precision: response?.precision ?? null,
    retrieved_at: response?.retrieved_at ?? null,
    source: response?.source ?? null,
    temporal_evidence: Array.isArray(response?.temporal_evidence) ? response.temporal_evidence : [],
    raw: response ?? null,
  };
}

// Map a raw MCP `web_read` tool result to a candidate read record. Kept separate from the transport so
// the `isError` / error-payload classification can be unit-tested against the real envelope shape
// without a live gateway.
export function buildCandidateReadFromToolResult({ candidate, result }) {
  const url = candidate?.url ?? null;
  const { value, isError, parseError } = parseToolResult(result);
  if (parseError) return buildCandidateReadRecord({ candidate, url, error: parseError });
  return buildCandidateReadRecord({ candidate, url, response: value, isError });
}

export async function runSearchBatch(queries, call) {
  const searches = [];
  for (const params of queries) {
    const started_at = new Date().toISOString();
    const start = performance.now();
    let response;
    try {
      const parsed = parseToolResult(await call(params));
      response = parsed.value;
      const status = response?.http_status ?? response?.status;
      if (!response || (response.provider_attempts != null && (!Array.isArray(response.provider_attempts) ||
          response.provider_attempts.some(item => typeof item?.status !== 'string')))) {
        response = { error: { kind: 'invalid_response' } };
      } else if (!response.error?.kind && (response.error != null || parsed.isError || !Array.isArray(response.results) ||
          response.blocked_reason != null || invalidStatus(response) || (status != null && (status < 200 || status >= 300)))) {
        response = { ...response, error: { kind: status === 429 ? 'rate_limited' : 'invalid_response' } };
      }
    } catch {
      response = { error: { kind: 'transport_error' } };
    }
    const row = buildSearchEvidenceRecord({ params, response });
    const elapsed_ms = Math.round(performance.now() - start);
    const finished_at = new Date().toISOString();
    if (row.outbound_protection != null) {
      try { parseSearchProtection(row); } catch {
        row.error_kind ??= 'invalid_response';
        row.outbound_protection = null;
      }
    }
    searches.push({ ...row, started_at, finished_at, elapsed_ms });
    if (response.error || row.error_kind || !row.query_echo_ok || row.degraded || stopSignal(response) ||
        row.failure_classes.captcha || row.failure_classes.rate_limited ||
        stopsProviderBatch(row.provider_attempts)) {
      return { searches, stopped: true, untested: queries.length - searches.length };
    }
  }
  return { searches, stopped: false, untested: 0 };
}

export function summarizeProbe(searches, reads = []) {
  const results = searches.flatMap(search => search.results ?? []);
  return {
    searches: searches.length,
    supply: summarizeSupply(searches),
    results_total: results.length,
    results_with_publisher_instant: results.filter(hasPublisherInstant).length,
    results_with_published_on: results.filter(result => result.published_on).length,
    results_time_range_within: results.filter(result => result.time_range_status === 'within').length,
    results_time_range_outside: results.filter(result => result.time_range_status === 'outside').length,
    results_time_range_unverified: results.filter(result => result.time_range_status === 'unverified').length,
    query_echo_mismatches: searches.filter(search => search.query_echo_ok === false).length + reads.filter(read => read.query_echo_ok === false).length,
    reads: reads.length,
  };
}

export const DEFAULT_QUERIES = [
  { query: '中国 经济 政策', language: 'zh-CN' },
  { query: 'SearXNG documentation', language: 'en' },
  { query: '全球 市场 最新 新闻', language: 'zh-CN', time_range: 'day', time_window_strict: true },
];

// MCP flags a failed tool call with `isError: true` and/or a typed `error` payload — for example an
// HTTP 403 that falls back to the renderer and ends at HTTP 502 `render_fallback_failed`. Parsing the
// JSON body alone would drop that verdict, so `isError` is returned alongside the parsed value.
function parseToolResult(result) {
  try {
    const { content } = result;
    if (!Array.isArray(content) || content.length !== 1 || content[0]?.type !== 'text' ||
        typeof content[0].text !== 'string' || (Object.hasOwn(result, 'isError') && typeof result.isError !== 'boolean')) {
      throw new Error();
    }
    const value = parseProtectionJson(Buffer.from(content[0].text));
    if (!value || typeof value !== 'object' || Array.isArray(value) ||
        (Object.hasOwn(result, 'structuredContent') && !isDeepStrictEqual(value, result.structuredContent))) {
      throw new Error();
    }
    return { value, isError: result.isError === true };
  } catch {
    return { value: null, isError: true, parseError: new Error('Invalid MCP tool response') };
  }
}

// Await a promise with a hard timeout. On timeout the in-flight call is cancelled via `controller`
// before rejecting: a bare `Promise.race` would leave the request running, so the next read would
// stack a second in-flight request on top of the orphaned one. The MCP SDK turns the abort into a
// `notifications/cancelled` to the server and drops the late response.
export async function withTimeout(promise, ms, label, controller) {
  let timer;
  try {
    return await Promise.race([
      promise,
      new Promise((_, reject) => {
        timer = setTimeout(() => {
          const error = new Error(`${label} timed out after ${ms}ms`);
          controller?.abort(error);
          reject(error);
        }, ms);
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

function isTimeoutError(error) {
  return /timed out after \d+ms/.test(String(error?.message ?? error));
}

async function readCandidate(client, candidate, timeoutMs) {
  const controller = new AbortController();
  try {
    const result = await withTimeout(
      client.callTool(
        { name: 'web_read', arguments: { url: candidate.url, render: 'auto', output: 'markdown' } },
        undefined,
        { signal: controller.signal },
      ),
      timeoutMs,
      'web_read',
      controller,
    );
    // A failed read can still return an HTTP 200 MCP envelope that carries `isError: true` and a typed
    // error payload, so the classification sees the whole tool result, not only its parsed body.
    return { record: buildCandidateReadFromToolResult({ candidate, result }), timedOut: false };
  } catch (error) {
    return { record: buildCandidateReadRecord({ candidate, url: candidate.url, error }), timedOut: isTimeoutError(error) };
  }
}

// Read the fixed candidates serially under the bounded budget. Reading stays strictly serial — each
// read is awaited before the next starts — so at most one request is ever in flight. A read that timed
// out leaves a request behind that the transport cannot abort at the socket level, so the batch stops
// there: the remaining candidates stay `unread` instead of stacking more in-flight reads.
export async function runCandidateReads({ toRead = [], read, onStop }) {
  const records = {};
  for (const candidate of toRead) {
    const { record, timedOut } = await read(candidate);
    records[candidate.url] = record;
    const raw = record.raw;
    if (timedOut || (!record.ok && !raw) || stopSignal(raw) || stopSignal(raw?.render_fallback)) {
      onStop?.();
      break;
    }
  }
  return records;
}

export function mergeSupplyReports(reports) {
  const seen = new Set();
  const searches = [];
  const host = reports[0]?.gateway_host;
  if (!host) throw new Error('Missing gateway host');
  for (const report of reports) {
    if (report.probe !== 'wag-search-quality-probe' || report.gateway_host !== host ||
        !Array.isArray(report.searches)) throw new Error('Incompatible probe report');
    for (const [index, row] of report.searches.entries()) {
      const id = row.trace_id || JSON.stringify([row.started_at ?? report.started_at, row.params, index]);
      if (seen.has(id)) throw new Error('Duplicate search trace');
      seen.add(id);
      searches.push(row);
    }
  }
  return { gateway_host: host, ...summarizeSupply(searches) };
}

export function auditSupply(plan, reports, providerMode) {
  if (providerMode) return hourlyCoverage(summarizeProviderObservations(reports), plan, true);
  const host = plan?.gateway_host;
  if (typeof host !== 'string' || !host.trim() || reports.some(report => report.gateway_host !== host)) {
    throw new Error('Incompatible coverage gateway host');
  }
  const hourly = reports.length ? mergeSupplyReports(reports).hourly : [];
  return { gateway_host: host, ...hourlyCoverage(hourly, plan, false) };
}

async function main() {
  const args = process.argv.slice(2);
  if (args.length) {
    if (!['--supply', '--provider-supply'].includes(args[0]) || args.length < 2) throw new Error('Expected --supply or --provider-supply REPORT.json [...]');
    const coverage = args[1] === '--coverage';
    const read = file => parseProtectionJson(fs.readFileSync(file));
    const reports = args.slice(coverage ? 3 : 1).map(read);
    const providerMode = args[0] === '--provider-supply';
    const summary = coverage ? auditSupply(read(args[2]), reports, providerMode) :
      providerMode ? summarizeProviderObservations(reports) : mergeSupplyReports(reports);
    console.log(JSON.stringify(summary, null, 2));
    return;
  }
  const token = process.env.GATEWAY_TOKEN ?? '';
  if (token.length < 32) throw new Error('GATEWAY_TOKEN is required (>=32 chars)');
  const gatewayUrl = process.env.GATEWAY_EVAL_URL ?? `http://yosef-server:${process.env.GATEWAY_PORT ?? '8930'}/mcp`;
  const queries = process.env.PROBE_QUERIES ? JSON.parse(process.env.PROBE_QUERIES) : DEFAULT_QUERIES;
  const maxReads = Number(process.env.PROBE_MAX_READS ?? '0');
  const readTimeoutMs = Number(process.env.PROBE_READ_TIMEOUT_MS ?? '20000');
  const candidateFixturePath = process.env.PROBE_CANDIDATES ?? '';
  const output = process.env.PROBE_OUTPUT ?? path.resolve('wag-search-quality-probe.json');
  const startedAt = new Date().toISOString();

  const transport = new StreamableHTTPClientTransport(new URL(gatewayUrl), { requestInit: { headers: { authorization: `Bearer ${token}` } } });
  const client = new Client({ name: 'wag-search-quality-probe', version: '1.0.0' });
  await client.connect(transport);
  try {
    const { searches, stopped, untested } = await runSearchBatch(queries,
      args => client.callTool({ name: 'web_search', arguments: args }));
    const readBudget = stopped ? 0 : maxReads;
    let readStopped = false;
    const readBatch = toRead => runCandidateReads({ toRead,
      read: candidate => readCandidate(client, candidate, readTimeoutMs),
      onStop: () => { readStopped = true; } });
    // Candidate mode reads only the fixed candidates, so the search-derived reads are skipped: the
    // shared PROBE_MAX_READS budget is never spent twice in a single run.
    const urls = planSearchReadUrls({ results: searches, maxReads: readBudget, candidateMode: Boolean(candidateFixturePath) });
    const reads = Object.values(await readBatch(urls.map(url => ({ url })))).map(({ url, ok, raw, error }) =>
      ok ? buildReadEvidenceRecord({ url, response: raw }) : { url, ok, error });

    // Candidate mode: read a fixed, labelled candidate set under the same bounded budget and emit a
    // complete quality report (denominator = every fixed candidate). It reuses the read budget and the
    // shared news-quality evaluator instead of a parallel module; candidates left out of the budget
    // stay in the denominator as `unread`, and the complete raw MCP read payload is preserved.
    let candidateReport = null;
    if (candidateFixturePath) {
      const fixture = JSON.parse(fs.readFileSync(path.resolve(candidateFixturePath), 'utf8'));
      const candidates = Array.isArray(fixture?.candidates) ? fixture.candidates : Array.isArray(fixture) ? fixture : [];
      const { budget, planned, toRead, unread } = selectCandidateReads(candidates, readBudget);
      const candidateReads = await readBatch(toRead);
      const window = fixture?.window ?? {
        start: process.env.PROBE_WINDOW_START ?? null,
        end: process.env.PROBE_WINDOW_END ?? null,
      };
      candidateReport = {
        fixture: path.relative(process.cwd(), path.resolve(candidateFixturePath)),
        budget,
        planned,
        unread_planned: unread.length,
        ...evaluateNewsQuality({
          query: fixture?.query ?? null,
          language: fixture?.language ?? null,
          time_range: fixture?.time_range ?? null,
          window,
          candidates,
          reads: candidateReads,
          require: fixture?.require ?? {},
        }),
      };
    }
    const evidence = {
      probe: 'wag-search-quality-probe',
      version: '1.0.0',
      gateway_host: new URL(gatewayUrl).host,
      started_at: startedAt,
      finished_at: new Date().toISOString(),
      window: { start: process.env.PROBE_WINDOW_START ?? null, end: process.env.PROBE_WINDOW_END ?? null },
      searches,
      reads,
      candidate_report: candidateReport,
      summary: { ...summarizeProbe(searches, reads), stopped: stopped || readStopped, untested, read_stopped: readStopped },
    };
    fs.mkdirSync(path.dirname(output), { recursive: true });
    fs.writeFileSync(output, `${JSON.stringify(evidence, null, 2)}\n`);
    if (stopped || readStopped) process.exitCode = 1;
    console.log(JSON.stringify({
      output,
      summary: evidence.summary,
      candidate_report: candidateReport && {
        denominator: candidateReport.denominator,
        read_ok: candidateReport.read_ok,
        read_failure: candidateReport.read_failure,
        unread: candidateReport.unread,
        both_satisfied: candidateReport.both_satisfied,
      },
    }, null, 2));
  } finally {
    await client.close().catch(() => {});
    await transport.close().catch(() => {});
  }
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  await main();
}
