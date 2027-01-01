import { isDeepStrictEqual } from 'node:util';
import { failureClasses } from './engine-health.mjs';
import { parseProtectionJson } from './outbound-protection.mjs';

// Renderers may omit the status, but any reported statuses must agree.
export function invalidStatus(response) {
  const codes = ['http_status', 'status'].filter(key => Object.hasOwn(response ?? {}, key)).map(key => response[key]);
  return codes.some(code => !Number.isInteger(code) || code < 100 || code > 599 || code !== codes[0]);
}

const stopReasons = new Set(['outbound_protection_refused', 'rate_limited', 'upstream_rate_limited',
  'token_rate_limit', 'captcha', 'access_denied', 'lock_busy', 'challenge_unknown']);

export function stopSignal(raw) {
  return raw?.retryable === false || invalidStatus(raw) || (raw?.http_status ?? raw?.status) === 429 ||
    (raw?.outbound_protection != null && raw.outbound_protection.status !== 'complete') ||
    stopReasons.has(raw?.error?.kind) || stopReasons.has(raw?.blocked_reason) || stopReasons.has(raw?.reason);
}

// MCP flags a failed tool call with `isError: true` and/or a typed `error` payload — for example an
// HTTP 403 that falls back to the renderer and ends at HTTP 502 `render_fallback_failed`. Parsing the
// JSON body alone would drop that verdict, so `isError` is returned alongside the parsed value.
export function parseToolResult(result) {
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

export function probeFailureClasses(response) {
  const failures = { ...response?.failure_classes };
  for (const [kind, count] of Object.entries(failureClasses(response?.unresponsive_engines))) {
    failures[kind] = Math.max(Number.isSafeInteger(failures[kind]) ? failures[kind] : 0, count);
  }
  return failures;
}

// A skipped native entry can describe a source outside the selected pool.
// An admitted source must belong to the pool actually sent by the gateway.
export function inconsistentEnginePool(response) {
  const pool = response?.engine_pool;
  const entries = response?.outbound_protection?.engines;
  if (pool == null || !Array.isArray(entries)) return false;
  if (pool.source !== 'config' || !Array.isArray(pool.engines) || !pool.engines.length ||
      pool.engines.some(name => typeof name !== 'string' || !name.trim())) return true;
  if (pool.cooling != null && !Array.isArray(pool.cooling)) return true;
  return entries.some(entry => entry?.status === 'admitted' &&
    (!pool.engines.includes(entry.engine) || pool.cooling?.includes(entry.engine)));
}

// Evaluation is stricter than routing a single user request. Preserve the
// current observation and stop even when another provider returned results.
export function searchBatchFailure(response) {
  const attempts = response?.provider_attempts;
  const status = response?.http_status ?? response?.status;
  const classes = response?.failure_classes;
  const engines = response?.outbound_protection?.engines;
  // Only the current pool records exclusions that affected this request.
  // The global cooldown snapshot can also include unrelated categories.
  const cooling = response?.engine_pool?.cooling;
  return stopSignal(response) || inconsistentEnginePool(response) || (status != null && (status < 200 || status >= 300)) ||
    (cooling != null && (!Array.isArray(cooling) || cooling.length > 0)) ||
    (classes != null && (typeof classes !== 'object' || Array.isArray(classes) ||
      Object.values(classes).some(count => count !== 0))) ||
    (response?.unresponsive_engines != null && (!Array.isArray(response.unresponsive_engines) ||
      response.unresponsive_engines.length > 0)) ||
    (Array.isArray(engines) && engines.some(entry => entry?.deadline_exceeded === true)) ||
    (attempts != null && (!Array.isArray(attempts) ||
      attempts.some(attempt => !['success', 'empty'].includes(attempt?.status))));
}
