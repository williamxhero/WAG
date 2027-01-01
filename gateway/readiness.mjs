import { isNativeRefusalReason, RELEASE_MINIMUM_ENGINES } from './outbound-protection.mjs';

export const DEFAULT_PROBE_TIMEOUT_MS = 10000;
const PUBLIC_EVIDENCE_LIFETIME_MS = 60000;
const SHA256 = /^[0-9a-f]{64}$/;
const PUBLIC_SNAPSHOT_REFUSALS = new Set(['lock_busy', 'operator_hold', 'evidence_unknown', 'cooldown',
  'engine_rate', 'domestic_rate', 'clock_error', 'unfinished_attempt', 'deadline_exceeded']);

function failure(kind, message, extra = {}) {
  return Object.assign(new Error(message), { kind, ...extra });
}

export function sanitizeDiagnostic(value, secrets = []) {
  let text = String(value ?? '');
  for (const secret of secrets.filter(Boolean).sort((a, b) => b.length - a.length)) text = text.split(secret).join('[redacted]');
  return text
    .replace(/\b(?:authorization|proxy-authorization)["']?\s*[:=]\s*[^\r\n]+/gi, '[redacted header]')
    .replace(/\bBearer\s+[^\s,"'<>]+/gi, 'Bearer [redacted]')
    .replace(/https?:\/\/[^\s"'<>]+/gi, raw => {
      try { const url = new URL(raw); url.username = ''; url.password = ''; url.search = ''; url.hash = ''; return url.href; }
      catch { return '[redacted URL]'; }
    })
    .replace(/\b([\w-]*(?:token|secret|password|api[_-]?key|credential|private[_-]?key|access[_-]?key)[\w-]*)["']?\s*[:=]\s*["']?[^\s,;"']+/gi, '$1=[redacted]')
    .replace(/[\x00-\x1f\x7f]/g, ' ')
    .slice(0, 240);
}

function publicDependency(name, evidence, supportedStatuses, lookupStatus, durationMs) {
  const status = supportedStatuses.includes(evidence?.status) ? evidence.status : lookupStatus;
  const ok = status === 'passed';
  return { name, scope: 'public_connectivity', ok, status, duration_ms: durationMs,
    ...(evidence?.reason != null ? { reason: evidence.reason } : {}),
    ...(evidence?.result_count != null ? { result_count: evidence.result_count } : {}),
    ...(evidence?.responsive_engine_count != null ? { responsive_engine_count: evidence.responsive_engine_count } : {}),
    ...(status === 'unknown' || status === 'not_checked' ? { public_unknown: true } : {}) };
}

// Only classify observations carried by the snapshot. Zero retained hits can
// follow filtering, and zero responders does not prove an upstream outage.
export function searchReadinessDiagnostic(search) {
  if (search?.lookup_reason === 'evidence_expired') return 'evidence_expired';
  if (search?.lookup_reason === 'evidence_unknown') return 'evidence_unknown';
  if (search?.lookup_reason != null) return 'lookup_blocked';
  if (search?.status === 'passed') return 'passed';
  if (search?.status === 'refused') return 'refused';
  if (search?.status !== 'degraded') return 'evidence_unknown';
  if (search.reason === 'operation_failed') return 'operation_failed';
  const { result_count: hits, responsive_engine_count: responders } = search;
  if (Number.isSafeInteger(responders) && responders >= 0 && Number.isSafeInteger(hits) && hits >= 0) {
    if (responders === 0) return 'no_responsive_engines';
    if (hits === 0) return 'empty_with_responses';
    if (responders < RELEASE_MINIMUM_ENGINES) return 'insufficient_responsive_engines';
  }
  return search.reason === 'quality_failed' ? 'quality_failed' : 'degraded';
}

function validDescriptor(value) {
  if (value?.version !== 2 || value.contract !== 'wag.outbound.v2' || typeof value.enabled !== 'boolean') return false;
  if (!value.enabled) return Object.keys(value).length === 3;
  if (Object.keys(value).length !== 8) return false;
  if (!['artifact_digest', 'registry_digest', 'config_digest'].every(key =>
    typeof value[key] === 'string' && SHA256.test(value[key]))) return false;
  return value.admission === 'available' ? value.reason === null
    : value.admission === 'blocked' && isNativeRefusalReason(value.reason);
}

function evidenceLifetime(evidence, descriptor, elapsed) {
  if (descriptor?.enabled !== true || descriptor.admission !== 'available'
      || !SHA256.test(descriptor.artifact_digest) || !SHA256.test(descriptor.config_digest)
      || evidence?.version !== descriptor.version || evidence.artifact_digest !== descriptor.artifact_digest
      || evidence.config_digest !== descriptor.config_digest
      || !Number.isFinite(evidence.age_s) || evidence.age_s < 0 || elapsed < 0) return null;
  return PUBLIC_EVIDENCE_LIFETIME_MS - evidence.age_s * 1000 - elapsed;
}

async function responseText(response) {
  const reader = response.body?.getReader();
  if (!reader) return '';
  const chunks = [];
  let bytes = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      bytes += value.byteLength;
      // The native SearXNG /config response includes the complete configured
      // engine inventory. The production inventory is currently about 114 KiB
      // before the protection descriptor is enabled, so 64 KiB rejects a
      // legitimate core response. Keep a bounded 256 KiB ceiling instead of
      // accepting an unbounded dependency body.
      if (bytes > 256 * 1024) throw failure('dependency_response_too_large', 'Dependency probe response exceeds 256 KiB');
      chunks.push(Buffer.from(value));
    }
    return Buffer.concat(chunks).toString('utf8');
  } finally {
    await reader.cancel().catch(() => {});
  }
}

async function probeJson(url, options, label) {
  const response = await fetch(url, { ...options, redirect: 'error' });
  const text = await responseText(response);
  let body;
  try { body = JSON.parse(text); } catch { /* Non-JSON error bodies still carry a useful HTTP diagnostic. */ }
  if (!response.ok) throw failure('dependency_http_status', `${label} returned HTTP ${response.status}: ${text}`, { httpStatus: response.status });
  if (body === undefined) throw failure('dependency_invalid_data', `${label} returned invalid JSON`, { httpStatus: response.status });
  return { body, http_status: response.status, server_timing: response.headers.get('server-timing') };
}

// Deadlines include DNS, connection establishment and response-body consumption.
export function createReadiness({ searxUrl, crawlUrl, crawlToken, protectionState, generalDefaultCount,
  secrets = [], cacheMs = 10000, probeTimeoutMs = DEFAULT_PROBE_TIMEOUT_MS, now = () => Math.floor(performance.now()), wallNow = Date.now }) {
  let cached;
  let cacheExpiresAt = 0;
  let inFlight;
  const redact = value => sanitizeDiagnostic(value, [crawlToken, ...secrets]);
  async function probe(name, scope, operation) {
    const started = now();
    const controller = new AbortController();
    let timer;
    try {
      const detail = await Promise.race([
        Promise.resolve().then(() => operation(controller.signal)),
        new Promise((_, reject) => { timer = setTimeout(() => { const error = failure('dependency_timeout', `${name} probe deadline exceeded`); controller.abort(error); reject(error); }, probeTimeoutMs); }),
      ]);
      return { name, scope, ok: true, duration_ms: now() - started, ...detail };
    } catch (error) {
      return {
        name, scope, ok: false, duration_ms: now() - started,
        error: { kind: controller.signal.aborted ? 'dependency_timeout' : error.kind ?? 'dependency_error', message: redact(error.message ?? error),
          ...(error.httpStatus ? { http_status: error.httpStatus } : {}),
          ...(error.cause?.code || error.code ? { code: redact(error.cause?.code ?? error.code) } : {}) },
      };
    } finally { clearTimeout(timer); }
  }
  async function check() {
    const started = now();
    const configProbe = probe('searxng_config', 'core', async signal => {
      const { body, http_status } = await probeJson(`${searxUrl.replace(/\/+$/, '')}/config`, { signal }, 'SearXNG config');
      const nonemptyString = value => typeof value === 'string' && value.trim().length > 0;
      if (!Array.isArray(body?.categories) || !body.categories.every(nonemptyString)
          || !Array.isArray(body?.engines) || !body.engines.every(engine =>
            nonemptyString(engine?.name) && Array.isArray(engine.categories) && engine.categories.every(nonemptyString))) {
        throw failure('dependency_invalid_data', 'SearXNG config has invalid categories or engines', { httpStatus: http_status });
      }
      const descriptor = body.outbound_protection;
      if (descriptor !== undefined && !validDescriptor(descriptor)) {
        throw failure('dependency_invalid_data', 'SearXNG protection descriptor is invalid', { httpStatus: http_status });
      }
      const defaults = generalDefaultCount?.(body.engines);
      return { http_status, categories_count: body.categories.length, engines_count: body.engines.length, descriptor,
        ...(defaults === undefined ? {} : { general_default_count: defaults, release_minimum_engines: RELEASE_MINIMUM_ENGINES }) };
    });
    const [config, crawler, snapshot] = await Promise.all([
      configProbe,
      probe('crawl4ai', 'core', async signal => {
        const { body, http_status } = await probeJson(`${crawlUrl.replace(/\/+$/, '')}/readyz`, { headers: { authorization: `Bearer ${crawlToken}` }, signal }, 'Crawl4AI');
        if (body?.ok !== true || body?.initialized !== true || body?.lifecycle !== 'ready') throw failure('crawler_uninitialized', 'Crawl4AI lifecycle is not ready', { httpStatus: http_status });
        return { http_status, initialized: true, lifecycle: 'ready' };
      }),
      probe('protection_snapshot', 'public_connectivity', async signal => {
        if (!protectionState) return {};
        // Native /config and the CLI both take the same nonblocking exclusive
        // ledger lock. Sequence those reads inside the existing probe deadline.
        if (protectionState.configured) {
          const native = await configProbe;
          if (!native.ok || signal.aborted) return {};
        }
        try {
          const result = await protectionState.snapshot({ signal });
          return { available: result?.enabled === true, evidence: result?.public_snapshot, identity: result?.descriptor };
        } catch (error) {
          if (!PUBLIC_SNAPSHOT_REFUSALS.has(error?.reason)) throw error;
          return { available: true, evidence: null, refusal: error.reason };
        }
      }),
    ]);
    const { descriptor, ...searxng } = config;
    const { evidence, duration_ms: snapshotDuration } = snapshot;
    const finished = now();
    const localConfigured = protectionState?.configured || Boolean(snapshot.identity);
    const nativeEnabled = descriptor?.enabled === true;
    const identityMatches = nativeEnabled && snapshot.identity && ['artifact_digest', 'registry_digest', 'config_digest']
      .every(key => snapshot.identity[key] === descriptor[key]);
    const remaining = snapshot.available && identityMatches
      ? evidenceLifetime(evidence, descriptor, finished - started) : null;
    const lookupStatus = snapshot.ok && evidence === undefined ? 'not_checked' : 'unknown';
    const search = publicDependency('searxng_search', remaining > 0 ? evidence.search : undefined,
      ['passed', 'degraded', 'refused', 'not_checked', 'unknown'], lookupStatus, snapshotDuration);
    const egress = publicDependency('egress_proxy', remaining > 0 ? evidence.egress : undefined,
      ['passed', 'degraded', 'not_checked'], lookupStatus, snapshotDuration);
    // A local evidence lookup failure says nothing about the last provider outcome.
    const lookupReason = snapshot.refusal ?? (descriptor?.admission === 'blocked' ? descriptor.reason
      : remaining !== null && remaining <= 0 ? 'evidence_expired'
      : identityMatches && snapshot.available && evidence === undefined ? 'evidence_unknown' : null);
    if (lookupReason) search.lookup_reason = egress.lookup_reason = lookupReason;
    search.diagnostic = searchReadinessDiagnostic(search);
    if (searxng.ok && localConfigured && (!nativeEnabled || snapshot.identity && !identityMatches)) {
      searxng.ok = false;
      searxng.error = { kind: 'protection_identity_mismatch', message: 'SearXNG protection identity differs from WAG configuration' };
    } else if (searxng.ok && descriptor?.admission === 'blocked' && !PUBLIC_SNAPSHOT_REFUSALS.has(descriptor.reason)) {
      searxng.ok = false;
      searxng.error = { kind: 'protection_unavailable', message: 'Native protection unavailable', reason: descriptor.reason };
    } else if (searxng.ok && (localConfigured || nativeEnabled) && !snapshot.available) {
      searxng.ok = false;
      searxng.error = { kind: 'protection_unavailable', message: 'SearXNG protection runtime could not be verified' };
    }
    const core_ok = searxng.ok && crawler.ok;
    const public_connectivity_ok = search.ok && egress.ok;
    cacheExpiresAt = finished + (remaining > 0 ? Math.min(cacheMs, remaining) : cacheMs);
    return { checked_at: new Date(wallNow()).toISOString(), ok: core_ok && public_connectivity_ok, core_ok, public_connectivity_ok,
      status: !core_ok ? 'failed' : public_connectivity_ok ? 'passed' : 'degraded',
      dependencies: [searxng, crawler, search, egress] };
  }
  return async function getReadiness() {
    if (inFlight) return inFlight;
    if (cached && now() < cacheExpiresAt) return cached;
    inFlight = check().then(value => { cached = value; return value; }).finally(() => { inFlight = undefined; });
    return inFlight;
  };
}
