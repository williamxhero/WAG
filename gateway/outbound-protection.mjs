import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const moduleDirectory = path.dirname(fileURLToPath(import.meta.url));
const parent = path.dirname(moduleDirectory);
const installationRoot = path.basename(parent) === 'runtime' ? path.dirname(parent) : parent;
const CLI = path.join(installationRoot, 'scripts', 'searxng-protection-state.py');
const CONTRACT = 'wag.outbound.v2';
export const RELEASE_MINIMUM_ENGINES = 2;
const VERSION = 2;
const MAX_OUTPUT = 16 * 1024;
const MAX_TIMEOUT = 1000;
const NATIVE_REASONS = new Set([
  'engine_rate', 'domestic_rate', 'cooldown', 'operator_hold', 'lock_busy', 'storage_error',
  'clock_error', 'unfinished_attempt', 'identity_error', 'schema_error', 'import_error',
  'provenance_error', 'capability_refused', 'route_unsupported', 'deadline_exceeded',
  'helper_refused', 'redirect_refused', 'protocol_retry_refused', 'challenge_unknown',
  'release_consumed', 'evidence_unknown',
]);
export function isNativeRefusalReason(reason) {
  return NATIVE_REASONS.has(reason);
}

const REASONS = new Set([
  ...NATIVE_REASONS, 'invalid_root', 'invalid_release_id', 'manifest_required',
  'invalid_response', 'output_too_large', 'unsafe_interpreter',
]);

function fields(value, expected) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && Object.keys(value).length === expected.length && expected.every(key => Object.hasOwn(value, key));
}

function hex(value, length) {
  return typeof value === 'string' && value.length === length && !/[^a-f0-9]/.test(value);
}

// JSON.parse validates syntax but silently overwrites duplicate names. Scan
// only structural tokens in the validated text, decoding escapes in keys.
export function parseProtectionJson(bytes) {
  const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  const value = JSON.parse(text);
  const objects = [];
  for (const match of text.matchAll(/([{}])|("(?:[^"\\]|\\.)*")(\s*:)?/g)) {
    const token = match[1];
    const key = match[2];
    const colon = match[3];
    if (token === '{') objects.push(new Set());
    else if (token === '}') objects.pop();
    else if (colon) {
      const names = objects.at(-1);
      const name = JSON.parse(key);
      if (names.has(name)) throw new SyntaxError('Duplicate JSON key');
      names.add(name);
    }
  }
  return value;
}

function validEvidence(value, descriptor) {
  return fields(value, ['version', 'release_id', 'artifact_digest', 'config_digest', 'checked_at', 'age_s', 'search', 'egress'])
    && value.version === VERSION && hex(value.release_id, 32)
    && value.artifact_digest === descriptor.artifact_digest && value.config_digest === descriptor.config_digest
    && typeof value.checked_at === 'string' && value.checked_at.length <= 80
    && /(?:Z|[+-]\d{2}:?\d{2})$/.test(value.checked_at) && Number.isFinite(Date.parse(value.checked_at))
    && Number.isFinite(value.age_s) && value.age_s >= 0 && value.age_s <= 60
    && fields(value.search, ['status', 'result_count', 'responsive_engine_count', 'protection_status', 'quality_evidence_digest', 'reason'])
    && ['passed', 'degraded', 'refused', 'not_checked', 'unknown'].includes(value.search.status)
    && ['result_count', 'responsive_engine_count'].every(key => value.search[key] === null
      || (Number.isSafeInteger(value.search[key]) && value.search[key] >= 0))
    && [null, 'complete', 'partial', 'refused', 'unfinished'].includes(value.search.protection_status)
    && (value.search.quality_evidence_digest === null || hex(value.search.quality_evidence_digest, 64))
    && fields(value.egress, ['status', 'reason'])
    && ['passed', 'degraded', 'not_checked'].includes(value.egress.status)
    && [null, 'not_checked', 'connect_failed', 'deadline_exceeded', 'provenance_error'].includes(value.egress.reason)
    && (value.egress.status !== 'passed' || value.egress.reason === null)
    && (value.search.reason === null || NATIVE_REASONS.has(value.search.reason)
      || ['empty', 'quality_failed', 'public_not_checked', 'operation_failed'].includes(value.search.reason))
    && (value.search.status !== 'passed' || (value.search.reason === null && value.search.result_count > 0
      && value.search.responsive_engine_count >= RELEASE_MINIMUM_ENGINES && value.search.protection_status === 'complete'
      && hex(value.search.quality_evidence_digest, 64)));
}

function validateSnapshot(value) {
  const hasEvidence = Object.hasOwn(value ?? {}, 'public_snapshot');
  if (!fields(value, hasEvidence ? ['enabled', 'descriptor', 'public_snapshot'] : ['enabled', 'descriptor'])
      || value.enabled !== true) throw new ProtectionError('invalid_response');
  const descriptor = value.descriptor;
  if (!fields(descriptor, ['version', 'contract', 'artifact_digest', 'config_digest', 'registry_digest'])
      || descriptor.version !== VERSION || descriptor.contract !== CONTRACT
      || !['artifact_digest', 'config_digest', 'registry_digest'].every(key => hex(descriptor[key], 64))
      || (hasEvidence && !validEvidence(value.public_snapshot, descriptor))) throw new ProtectionError('invalid_response');
  return value;
}

function parseResponse(code, stdout) {
  if (code !== 0 && code !== 1) throw new ProtectionError('cli_error');
  let value;
  try { value = parseProtectionJson(stdout); }
  catch { throw new ProtectionError('parse_error'); }
  if (code === 1) {
    if (!fields(value, ['error', 'reason']) || value.error !== true || !REASONS.has(value.reason)) {
      throw new ProtectionError('invalid_response');
    }
    throw new ProtectionError(value.reason);
  }
  return value;
}

export class OutboundProtectionState {
  constructor({ root, manifestPath, manifestDigest, pythonPath, synthetic = false, timeoutMs = MAX_TIMEOUT }) {
    this.root = root;
    this.manifestPath = manifestPath;
    this.manifestDigest = manifestDigest;
    this.pythonPath = pythonPath;
    this.synthetic = synthetic;
    this.timeoutMs = timeoutMs;
  }

  get configured() {
    return Boolean(this.manifestPath || this.manifestDigest || this.synthetic);
  }

  async snapshot({ signal } = {}) {
    if (!this.configured) return { enabled: false };
    return validateSnapshot(await this._runCli('snapshot', [], signal));
  }

  async consumeReleaseIngress(releaseId, { signal } = {}) {
    if (!isReleaseId(releaseId)) {
      throw new TypeError('releaseId must be a 32-character lowercase hex string');
    }
    const result = await this._runCli('consume-release-ingress', ['--release-id', releaseId], signal);
    if (!fields(result, ['success']) || result.success !== true) throw new ProtectionError('invalid_response');
    return result;
  }

  async _runCli(command, extraArgs, signal) {
    if (!this.manifestPath) throw new ProtectionError('manifest_required');
    if (!path.isAbsolute(this.pythonPath ?? '')) throw new ProtectionError('unsafe_interpreter');
    if ((!this.synthetic || this.manifestDigest !== undefined) && !hex(this.manifestDigest, 64)) {
      throw new ProtectionError('provenance_error');
    }
    if (signal?.aborted) throw new ProtectionError('timeout');
    const args = ['-I', '-S', '-B', CLI, command, '--root', this.root, '--manifest', this.manifestPath,
      ...(this.synthetic ? ['--synthetic'] : []), ...extraArgs,
      ...(this.manifestDigest ? ['--manifest-digest', this.manifestDigest] : [])];
    return new Promise((resolve, reject) => {
      const child = spawn(this.pythonPath, args, { stdio: ['ignore', 'pipe', 'ignore'], windowsHide: true });
      const chunks = [];
      let bytes = 0;
      let stopReason;
      const stop = reason => {
        if (stopReason) return;
        stopReason = reason;
        child.kill('SIGKILL');
      };
      const abort = () => stop('timeout');
      const timer = setTimeout(abort, this.timeoutMs);
      signal?.addEventListener('abort', abort, { once: true });
      if (signal?.aborted) abort();
      const cleanup = () => {
        clearTimeout(timer);
        signal?.removeEventListener('abort', abort);
      };
      child.stdout.on('data', chunk => {
        if (stopReason) return;
        bytes += chunk.length;
        if (bytes > MAX_OUTPUT) stop('output_too_large');
        else chunks.push(chunk);
      });
      child.once('error', () => {
        cleanup();
        reject(new ProtectionError(stopReason ?? 'spawn_error'));
      });
      child.once('close', code => {
        cleanup();
        if (stopReason) return reject(new ProtectionError(stopReason));
        try { resolve(parseResponse(code, Buffer.concat(chunks))); }
        catch (error) { reject(error); }
      });
    });
  }
}

export function createOutboundProtectionState(config) {
  if (typeof config?.root !== 'string' || !config.root) throw new TypeError('config.root is required');
  const timeout = config.timeoutMs ?? MAX_TIMEOUT;
  if (!Number.isSafeInteger(timeout) || timeout < 1) throw new TypeError('timeoutMs must be a positive integer');
  return new OutboundProtectionState({ ...config, timeoutMs: Math.min(timeout, MAX_TIMEOUT) });
}

export class ProtectionError extends Error {
  constructor(reason) {
    super('SearXNG protection state unavailable');
    this.name = 'ProtectionError';
    this.reason = reason;
  }
}

export function isReleaseId(value) {
  return hex(value, 32);
}

const ENGINE_OUTCOMES = new Set(['ok', 'empty', 'captcha', 'access_denied', 'rate_limited',
  'challenge_unknown', 'timeout', 'error', 'parser_error', 'response_limit', 'redirect_refused',
  'protocol_retry_refused', 'helper_refused', 'interrupted', 'runtime_error', 'request_refused',
  'cancelled', 'not_sent', 'unknown_terminated']);
const IDENTITY_KEYS = ['artifact_digest', 'registry_digest', 'config_digest'];
const LABEL = /^[\p{L}\p{N} _.'()&+-]{1,64}$/u;

export function protectionRefusal(reason = 'provenance_error', summary) {
  const safeReason = REASONS.has(reason) || ENGINE_OUTCOMES.has(reason) ? reason : 'provenance_error';
  return Object.assign(new Error('SearXNG outbound protection refused the search'), {
    kind: 'outbound_protection_refused', blockedReason: safeReason, retryable: false,
    ...(summary ? { protection: summary } : {}),
  });
}

function validEngine(entry) {
  return fields(entry, ['engine', 'category', 'status', 'reason', 'outcome', 'reservations',
    'connection_attempts', 'http_attempts', 'result_count', 'elapsed_s', 'deadline_exceeded'])
    && [entry.engine, entry.category].every(value => typeof value === 'string' && LABEL.test(value) && value.trim() === value)
    && ['admitted', 'refused', 'unfinished', 'skipped'].includes(entry.status)
    && (entry.reason === null || REASONS.has(entry.reason) || entry.reason === 'cancelled')
    && (entry.status === 'admitted' ? ENGINE_OUTCOMES.has(entry.outcome) && entry.reason === null : entry.outcome === null)
    && (entry.status === 'skipped' ? entry.reason === null : entry.status === 'admitted' || entry.reason !== null)
    && Number.isSafeInteger(entry.reservations) && entry.reservations >= 0
    && ['connection_attempts', 'http_attempts', 'result_count'].every(key => entry[key] === null
      || Number.isSafeInteger(entry[key]) && entry[key] >= 0)
    && (entry.elapsed_s === null || Number.isFinite(entry.elapsed_s) && entry.elapsed_s >= 0)
    && typeof entry.deadline_exceeded === 'boolean';
}

export function protectionReason(summary) {
  if (summary.status === 'unfinished') return 'unfinished_attempt';
  const refusal = summary.engines.find(entry => entry.reason !== null)?.reason;
  const outcome = summary.engines.find(entry => entry.outcome && !['ok', 'empty'].includes(entry.outcome))?.outcome;
  return refusal ?? outcome ?? 'evidence_unknown';
}

export function responsiveEngineCount(summary) {
  return new Set(summary.engines.filter(entry => entry.status === 'admitted'
    && !entry.deadline_exceeded && ['ok', 'empty'].includes(entry.outcome)).map(entry => entry.engine)).size;
}

export function parseSearchProtection(body, expected) {
  const summary = body?.outbound_protection;
  if (summary === undefined || (fields(summary, ['version', 'contract', 'enabled'])
      && summary.enabled === false && summary.version === VERSION && summary.contract === CONTRACT)) {
    if (expected) throw protectionRefusal();
    return null;
  }
  if (!fields(summary, ['version', 'enabled', 'contract', ...IDENTITY_KEYS, 'status', 'retryable', 'engines'])
      || summary.enabled !== true || summary.version !== VERSION || summary.contract !== CONTRACT
      || !Array.isArray(summary.engines) || summary.engines.length > 64 || !summary.engines.every(validEngine)
      || !hex(summary.config_digest, 64)
      || !IDENTITY_KEYS.slice(0, 2).every(key => hex(summary[key], 64) || summary[key] === null && summary.status === 'refused')
      || expected && !IDENTITY_KEYS.every(key => summary[key] === expected[key])) throw protectionRefusal();
  const engines = summary.engines;
  const complete = engines.every(entry => entry.status === 'skipped'
    || entry.status === 'admitted' && ['ok', 'empty'].includes(entry.outcome));
  const status = complete ? 'complete' : engines.some(entry => entry.status === 'unfinished') ? 'unfinished'
    : engines.some(entry => entry.status === 'admitted') ? 'partial' : 'refused';
  if (summary.status !== status || summary.retryable !== (status === 'complete')) throw protectionRefusal();
  return summary;
}
