// Engine supply governance (SPEC issue #74).
//
// SearXNG already carries most of the circuit-breaker behaviour this repository needs: each engine
// owns a `suspended_time` and reports `暂停服务: 验证码` / `暂停服务: 超时` while it is suspended, so a
// failed engine is *not* re-triggered on every request. WAG's minimal job is the rest:
//
//   1. Normalize the raw SearXNG failure strings into a stable enum so cooldown decisions and reports
//      stop depending on Chinese prose.
//   2. Layer the searchable engines into explicit, opt-in pools (general / news / strict) so a
//      `time_range` query only ever asks engines that can actually honour the window — SearXNG
//      silently skips `time_range_support=false` engines, which is what made strict day searches
//      return zero results.
//   3. Add a *bounded, in-memory* local cooldown for the failure classes that arrive *without* a
//      SearXNG `suspended_time` (`timeout` / `upstream_error` / `crash`), so those are not retried on
//      every single request. Reviewed pools additionally retain exclusions until operator review.

import { lstatSync, mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';

export const FAILURE_CLASSES = ['captcha', 'timeout', 'rate_limited', 'upstream_error', 'crash', 'forbidden', 'unknown'];

// Raw-reason matchers taken from the SPEC #74 sampling matrix (the exact strings the live engines
// returned), plus their English equivalents for the fixture/HTTP layer. Order matters only in that
// the more specific classes are checked before the generic ones.
const CAPTCHA = /验证码|captcha/i;
const TIMEOUT = /超时|timed?\s*out|timeout/i;
const RATE_LIMITED = /频繁|限流|too many requests|rate[\s_-]?limit|^429$|\b(?:http(?:\/\d(?:\.\d)?)?|status(?: code)?)[:\s=]+429\b/i;
const UPSTREAM_ERROR = /服务器\s*API\s*错误|(?:server|upstream)[\s_-]*(?:api[\s_-]*)?error|bad gateway|service unavailable|^(?:parsing error|http error|解析错误|HTTP 错误)$/i;
const CRASH = /崩溃|crash|panic/i;
const FORBIDDEN = /拒绝访问|forbidden|access denied|blocked|^403$|\b(?:http(?:\/\d(?:\.\d)?)?|status(?: code)?)[:\s=]+403\b/i;
const SUSPENDED = /暂停服务|suspended/i;

// Map a raw SearXNG failure reason (for example `暂停服务: 验证码`) to a stable class. Anything we do
// not recognize is `unknown` — never silently folded into a class we would act on.
export function classifyFailureReason(raw) {
  const text = String(raw ?? '').trim();
  if (!text) return 'unknown';
  if (CAPTCHA.test(text)) return 'captcha';
  if (RATE_LIMITED.test(text)) return 'rate_limited';
  if (TIMEOUT.test(text)) return 'timeout';
  if (UPSTREAM_ERROR.test(text)) return 'upstream_error';
  if (CRASH.test(text)) return 'crash';
  if (FORBIDDEN.test(text)) return 'forbidden';
  return 'unknown';
}

function hasSearxngSuspension(raw) {
  return SUSPENDED.test(String(raw ?? ''));
}

// Failure counts by class for one response's `unresponsive_engines` list ([engine, reason] pairs).
export function failureClasses(unresponsiveEngines) {
  const counts = {};
  if (!Array.isArray(unresponsiveEngines)) return counts;
  for (const item of unresponsiveEngines) {
    if (!Array.isArray(item) || item.length < 2) continue;
    const failureClass = classifyFailureReason(item[1] ?? '');
    counts[failureClass] = (counts[failureClass] ?? 0) + 1;
  }
  return counts;
}

// `time_range_support` snapshot read from the live `GET /config` (SPEC #74 §1.2). An engine that is
// not listed is treated as *unsupported*: a strict pool must never include an engine SearXNG would
// silently skip, so unknown engines are rejected with the rest rather than trusted.
const TIME_RANGE_SUPPORT = new Map([
  ['quark', true],
  ['chinaso news', true],
  ['sina', true],
  ['naver news', true],
  // The image branches ignore the time range advertised by their web modules.
  ['baidu images', false],
  ['quark images', false],
  ['naver', true],
  ['yandex', false],
  ['bing', false],
  ['mwmbl', false],
  ['duckduckgo news', false],
]);

export function supportsTimeRange(engine) {
  return TIME_RANGE_SUPPORT.get(String(engine ?? '').trim().toLowerCase()) === true;
}

// Split a strict-layer pool into the engines that can honour a time window and the ones that cannot.
// The rejected engines are surfaced (never silently dropped) so an operator sees why their config
// thinned out in the startup log and in the `engine_pool` diagnostic.
export function validateStrictPool(engines) {
  const kept = [];
  const rejected = [];
  for (const engine of Array.isArray(engines) ? engines : []) {
    (supportsTimeRange(engine) ? kept : rejected).push(engine);
  }
  return { engines: kept, rejected };
}

export const DEFAULT_ENGINE_COOLDOWN_MS = 30000;
export const DEFAULT_ENGINE_STATE_TTL_MS = 90000;

// Failure classes that SearXNG reports *without* a `suspended_time`; only these get a local cooldown.
// `captcha` / `rate_limited` / `forbidden` carry their own suspension and are respected, not doubled.
export const LOCALLY_COOLED_CLASSES = new Set(['timeout', 'upstream_error', 'crash']);

// Comma-separated engine list: trimmed, empties dropped, duplicates collapsed, order preserved.
export function parseEngineList(value) {
  const seen = new Set();
  const engines = [];
  for (const raw of String(value ?? '').split(',')) {
    const engine = raw.trim();
    if (!engine || seen.has(engine)) continue;
    seen.add(engine);
    engines.push(engine);
  }
  return engines;
}

function readPositiveInt(value, fallback) {
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && parsed > 0 ? parsed : fallback;
}

// Read the opt-in pool configuration. Every value defaults to empty (or a bounded default), so an
// unconfigured deployment behaves exactly as before — this is the rollback guarantee.
export function enginePoolConfig(env = process.env) {
  const reviewedPool = (value, candidates) =>
    parseEngineList(value?.toLowerCase()).filter(engine => candidates.includes(engine));
  const news = reviewedPool(env.WAG_SEARCH_ENGINE_POOL_NEWS ?? 'chinaso news',
    ['chinaso news', 'google news', 'naver news', 'yahoo news', 'sina']);
  const images = parseEngineList(env.WAG_SEARCH_ENGINE_POOL_IMAGES);
  const candidates = ['yandex', 'keenable', 'mwmbl', 's1search', 'seznam', '360search', 'yahoo', 'fynd', 'grokipedia'];
  const defaultGeneral = env.WAG_SEARCH_REVIEWED_ONLY === '1'
    ? reviewedPool(env.WAG_SEARCH_ENGINE_POOL_GENERAL ?? 'yandex', candidates)
    : parseEngineList(env.WAG_SEARCH_ENGINE_POOL_GENERAL);
  // Kozmonavt and YaCy are staged for named evaluation only, even if listed in the default pool.
  const extra = reviewedPool(env.WAG_SEARCH_EXPLICIT_GENERAL, [...candidates, 'kozmonavt', 'yacy']);
  const defaults = new Set(parseEngineList(env.WAG_SEARCH_DEFAULT_IMAGES));
  return {
    // Keep the entire allowlist under health tracking, including explicit-only engines.
    defaultImages: env.WAG_SEARCH_DEFAULT_IMAGES === undefined ? images : images.filter(name => defaults.has(name)),
    defaultGeneral,
    reviewedOnly: env.WAG_SEARCH_REVIEWED_ONLY === '1',
    exclusionDir: env.WAG_SEARCH_EXCLUSION_DIR,
    pools: env.WAG_SEARCH_REVIEWED_ONLY === '1' ? {
      general: [...new Set([...defaultGeneral, ...extra])],
      news,
      images,
      strict: reviewedPool(env.WAG_SEARCH_ENGINE_POOL_STRICT ?? 'chinaso news', news.filter(supportsTimeRange)),
    } : {
      general: defaultGeneral,
      news: parseEngineList(env.WAG_SEARCH_ENGINE_POOL_NEWS),
      images,
      strict: parseEngineList(env.WAG_SEARCH_ENGINE_POOL_STRICT),
    },
    cooldownMs: readPositiveInt(env.WAG_SEARCH_ENGINE_COOLDOWN_MS, DEFAULT_ENGINE_COOLDOWN_MS),
    stateTtlMs: readPositiveInt(env.WAG_SEARCH_ENGINE_STATE_TTL_MS, DEFAULT_ENGINE_STATE_TTL_MS),
  };
}

// Bounded, in-memory engine health state. `cooldownMs` is the first-failure cooldown; each repeated
// failure doubles it up to `stateTtlMs`, so a persistently broken engine backs off instead of being
// retried on every request. Once the cooldown expires the engine is half-open: it is tried again, and
// a success clears its state while another failure extends the cooldown (bounded by `stateTtlMs`).
export function createEngineHealth({ cooldownMs = DEFAULT_ENGINE_COOLDOWN_MS, stateTtlMs = DEFAULT_ENGINE_STATE_TTL_MS,
  now = () => Date.now(), reviewedOnly = false, pools = {}, exclusionDir } = {}) {
  const entries = new Map();
  const reviewed = new Set(reviewedOnly ? Object.values(pools).flat() : []);
  const excluded = new Set();
  const marker = engine => join(exclusionDir, encodeURIComponent(engine) + '.disabled');

  function exclude(engine, reason) {
    if (!reviewed.has(engine) || excluded.has(engine)) return;
    excluded.add(engine);
    if (!exclusionDir) return;
    try {
      mkdirSync(exclusionDir, { recursive: true, mode: 0o700 });
      writeFileSync(marker(engine), reason + '\n', { flag: 'wx', mode: 0o600, flush: true });
    } catch (error) {
      if (error.code !== 'EEXIST') console.error('Unable to persist reviewed engine exclusion');
    }
  }

  function prune(t) {
    for (const [engine, entry] of entries) {
      if (!entry.probing && t >= entry.expiresAt) entries.delete(engine);
    }
  }

  // Only ordinary pools reopen automatically after a cooldown.
  function shouldSkip(engine, t = now()) {
    prune(t);
    if (excluded.has(engine)) return true;
    if (exclusionDir && reviewed.has(engine)) {
      try {
        if (lstatSync(marker(engine), { throwIfNoEntry: false })) return true;
      } catch {
        return true;
      }
    }
    const entry = entries.get(engine);
    return Boolean(entry && (entry.until > t || entry.probing));
  }

  function recordFailure(engine, rawReason, t = now()) {
    if (!engine) return { engine, failureClass: 'unknown', cooled: false };
    prune(t);
    const failureClass = classifyFailureReason(rawReason);
    if (failureClass !== 'unknown' || hasSearxngSuspension(rawReason)) exclude(engine, failureClass);
    // SearXNG's suspended responses already carry the engine's own backoff state.
    // Do not add a second WAG cooldown for a suspended timeout or upstream failure.
    if (!LOCALLY_COOLED_CLASSES.has(failureClass) || hasSearxngSuspension(rawReason)) {
      return { engine, failureClass, cooled: false };
    }
    const prior = entries.get(engine);
    const failures = prior ? prior.failures + 1 : 1;
    // Exponential backoff across failed half-open attempts, capped by the state TTL.
    const duration = Math.min(cooldownMs * (2 ** (failures - 1)), stateTtlMs);
    const until = t + duration;
    // At the cap, expiry would otherwise erase the failure history just as the probe opens.
    const expiresAt = duration === stateTtlMs ? until + stateTtlMs : t + stateTtlMs;
    entries.set(engine, { until, failures, reason: String(rawReason ?? ''), failure_class: failureClass, expiresAt });
    return { engine, failureClass, cooled: true, failures, until_ms: until };
  }

  function recordSuccess(engine) {
    entries.delete(engine);
  }

  // Diagnostic view of the currently-cooling engines.
  function snapshot(t = now()) {
    prune(t);
    const cooldown_engines = [];
    for (const [engine, entry] of entries) {
      if (entry.until > t) cooldown_engines.push({ engine, reason: entry.reason, failure_class: entry.failure_class, until_ms: entry.until });
    }
    return { cooldown_engines };
  }

  // Called synchronously after pool selection, before any await. The request owns only
  // entries it found half-open. A later failure replaces the object and invalidates the claim.
  function beginAttempt(engines) {
    const probes = new Map();
    for (const engine of engines ?? []) {
      const entry = entries.get(engine);
      if (entry) {
        entry.probing = true;
        probes.set(engine, entry);
      }
    }
    return {
      observe(response, t, protection) {
        // Only use the validated native summary when present. The legacy list
        // can contain translated text and details that must not reach diagnostics.
        if (protection) {
          const timedOut = new Set();
          const responsive = new Set();
          const unsuccessful = new Set();
          for (const { engine, status, outcome, reason } of protection.engines) {
            if (status === 'skipped') continue;
            if (reason === 'cooldown' || (status === 'admitted' &&
                ['captcha', 'rate_limited', 'challenge_unknown', 'access_denied', 'error',
                  'runtime_error', 'parser_error', 'redirect_refused', 'response_limit',
                  'protocol_retry_refused'].includes(outcome))) exclude(engine, reason ?? outcome);
            if (status === 'admitted' && (outcome === 'ok' || outcome === 'empty')) {
              responsive.add(engine);
            } else {
              unsuccessful.add(engine);
              if (status === 'admitted' && outcome === 'timeout') timedOut.add(engine);
            }
          }
          // An engine may have several category entries in the same request.
          for (const engine of timedOut) recordFailure(engine, 'timeout', t);
          for (const engine of responsive) {
            if (!unsuccessful.has(engine) && probes.has(engine) && probes.get(engine) === entries.get(engine)) {
              recordSuccess(engine);
            }
          }
          return;
        }
        const failed = new Set();
        for (const item of Array.isArray(response.unresponsive_engines) ? response.unresponsive_engines : []) {
          if (!Array.isArray(item) || !item[0] || failed.has(item[0])) continue;
          if (recordFailure(item[0], item[1], t).cooled) failed.add(item[0]);
        }
        for (const result of Array.isArray(response.results) ? response.results : []) {
          const engine = result?.engine;
          if (probes.has(engine) && probes.get(engine) === entries.get(engine)) recordSuccess(engine);
        }
      },
      release() {
        for (const entry of probes.values()) entry.probing = false;
      },
    };
  }

  return { shouldSkip, recordFailure, recordSuccess, snapshot, beginAttempt };
}

// Apply a configured pool for one layer: validate a strict pool against `time_range_support`, drop
// engines that are currently cooling, and report what was selected. Returns `null` when no pool is
// configured for the layer, so an unconfigured deployment sends no `engines=` parameter at all.
export function applyEnginePool({ layer, pools, health, now = Date.now }) {
  const configured = Array.isArray(pools?.[layer]) ? pools[layer] : [];
  if (configured.length === 0) return null;
  const validated = layer === 'strict' ? validateStrictPool(configured) : { engines: configured, rejected: [] };
  const engines = [];
  const cooling = [];
  for (const engine of validated.engines) {
    if (health?.shouldSkip(engine, now())) cooling.push(engine);
    else engines.push(engine);
  }
  return { layer, engines, configured, rejected: validated.rejected, cooling, source: 'config' };
}

// Local routing only. No provider probe or claim about upstream availability.
export function describeEnginePools(config, health = createEngineHealth(config)) {
  const report = {};
  const at = Date.now();
  for (const [layer, configured] of Object.entries(config.pools)) {
    const selection = applyEnginePool({ layer, pools: config.pools, health, now: () => at });
    const eligible = selection?.engines ?? [];
    const defaults = layer === 'general' ? config.defaultGeneral
      : layer === 'images' ? config.defaultImages : configured;
    report[layer] = {
      configured,
      defaults: eligible.filter(name => defaults.includes(name)),
      explicit_only: eligible.filter(name => !defaults.includes(name)),
      excluded: selection?.cooling ?? [],
      rejected: selection?.rejected ?? [],
    };
  }
  return report;
}

export function startupPoolLog(config) {
  const routing = describeEnginePools(config);
  const pools = {};
  for (const [layer, engines] of Object.entries(config.pools)) {
    const validated = layer === 'strict' ? validateStrictPool(engines) : { engines, rejected: [] };
    pools[layer] = { engines: validated.engines, ...(validated.rejected.length ? { rejected: validated.rejected } : {}) };
  }
  return {
    component: 'search-engine-pool', pools, startup_routing: routing,
    default_images: routing.images.defaults, default_general: routing.general.defaults,
    cooldown_ms: config.cooldownMs, state_ttl_ms: config.stateTtlMs,
  };
}
