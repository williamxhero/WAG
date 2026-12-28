// These failures affect every provider sharing the ledger. Quota refusals
// remain local to the attempted reservation, including its estimated cost.
export function isSharedBudgetFailure(status) {
  return ['budget_period_changed', 'budget_clock_invalid', 'budget_clock_regression', 'budget_storage_error'].includes(status);
}

export function stopsProviderBatch(attempts) {
  return attempts?.some(item => item.status === 'rate_limited' || isSharedBudgetFailure(item.status)) ?? false;
}

const DAY_MS = 24 * 60 * 60 * 1000;
const MONTH_MS = 30 * DAY_MS;

export const DEFAULT_PROVIDER_LIMITS = Object.freeze({
  baidu: Object.freeze({ dailyCalls: 50, monthlyCalls: 1500, monthlyCents: 0 }),
  aliyun: Object.freeze({ dailyCalls: 20, monthlyCents: 500 }),
  tencent: Object.freeze({ dailyCalls: 12, monthlyCents: 500 }),
});

export const DEFAULT_GLOBAL_MONTHLY_CENTS = 1000;

// SearchPro returns general/flagship. Keep previously supported lite/standard
// responses readable under the same documented-max reservation.
export function isTencentResponseVersion(value) {
  return value === 'general' || value === 'flagship' || value === 'lite' || value === 'standard';
}

const DIAGNOSTIC_STAGES = new Set(['transport', 'response_json', 'response_envelope', 'version_validation', 'pages_array',
  'page_json', 'record_validation', 'complete']);
const DIAGNOSTIC_TYPES = new Set(['undefined', 'null', 'boolean', 'number', 'string', 'array', 'object']);
const DIAGNOSTIC_KINDS = new Set(['aborted', 'authentication', 'invalid_response', 'invalid_transport_configuration',
  'invalid_transport_request', 'provider_version_mismatch', 'rate_limited', 'redirect_blocked', 'request_too_large',
  'response_too_large', 'timeout', 'transport_error', 'unsupported_encoding', 'unconfirmed_tariff', 'upstream_error']);
const DIAGNOSTIC_STAGE_FIELDS = Object.freeze({
  transport: ['auth_success', 'kind'],
  response_json: ['auth_success', 'kind', 'response_type'],
  response_envelope: ['auth_success', 'envelope_type', 'kind'],
  version_validation: ['auth_success', 'envelope_type', 'kind', 'version_type'],
  pages_array: ['auth_success', 'kind', 'page_count', 'page_type', 'pages_type', 'response_keys', 'query_echo_matches'],
  page_json: ['auth_success', 'kind', 'page_count', 'page_type', 'parsed_page_count'],
  record_validation: ['auth_success', 'kind', 'page_count', 'parsed_page_count', 'record_type', 'result_count'],
  complete: ['auth_success', 'page_count', 'parsed_page_count', 'result_count'],
});
const DIAGNOSTIC_TYPE_FIELDS = ['response_type', 'envelope_type', 'version_type', 'pages_type', 'page_type', 'record_type'];
const DIAGNOSTIC_COUNT_FIELDS = ['page_count', 'parsed_page_count', 'result_count'];

// Only documented SearchPro output fields. Unknown keys can themselves contain private data.
const SEARCH_PRO_FIELDS = new Set(['Query', 'Pages', 'Version', 'Msg', 'RequestId']);
export function tencentResponseKeys(response) {
  return Object.keys(response).filter(key => SEARCH_PRO_FIELDS.has(key));
}

export function projectProviderDiagnostic(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || !DIAGNOSTIC_STAGES.has(value.stage)) return null;
  const allowed = new Set(['stage', ...DIAGNOSTIC_STAGE_FIELDS[value.stage]]);
  if (Object.keys(value).some(key => !allowed.has(key))) return null;
  const projected = { stage: value.stage };
  if (Object.hasOwn(value, 'auth_success')) {
    if (value.auth_success !== null && typeof value.auth_success !== 'boolean') return null;
    if (value.stage === 'complete' ? value.auth_success !== true : value.auth_success === true) return null;
    if (value.auth_success === false && value.kind !== 'authentication') return null;
    projected.auth_success = value.auth_success;
  } else if (value.stage === 'complete') return null;
  if (Object.hasOwn(value, 'kind')) {
    if (!DIAGNOSTIC_KINDS.has(value.kind)) return null;
    projected.kind = value.kind;
  }
  for (const key of DIAGNOSTIC_TYPE_FIELDS) {
    if (Object.hasOwn(value, key)) {
      if (!DIAGNOSTIC_TYPES.has(value[key])) return null;
      projected[key] = value[key];
    }
  }
  if (Object.hasOwn(value, 'response_keys')) {
    const keys = value.response_keys;
    if (!Array.isArray(keys) || keys.length > SEARCH_PRO_FIELDS.size ||
        new Set(keys).size !== keys.length || !Array.from(keys).every(key => SEARCH_PRO_FIELDS.has(key))) return null;
    projected.response_keys = Object.freeze([...keys]);
  }
  if (Object.hasOwn(value, 'query_echo_matches')) {
    if (!projected.response_keys?.includes('Query') || typeof value.query_echo_matches !== 'boolean') return null;
    projected.query_echo_matches = value.query_echo_matches;
  }
  for (const key of DIAGNOSTIC_COUNT_FIELDS) {
    if (Object.hasOwn(value, key)) {
      const maximum = key === 'result_count' ? 50 : 1_048_576;
      if (!Number.isSafeInteger(value[key]) || value[key] < 0 || value[key] > maximum) return null;
      projected[key] = value[key];
    }
  }
  if (Object.hasOwn(value, 'page_count') && Object.hasOwn(value, 'parsed_page_count') && value.parsed_page_count > value.page_count) return null;
  if (Object.hasOwn(value, 'result_count') && Object.hasOwn(value, 'parsed_page_count') && value.result_count > value.parsed_page_count) return null;
  if (value.stage === 'complete' && (!Object.hasOwn(value, 'page_count') || !Object.hasOwn(value, 'parsed_page_count') ||
      !Object.hasOwn(value, 'result_count') || value.page_count !== value.parsed_page_count || value.result_count > value.parsed_page_count)) return null;
  return Object.freeze(projected);
}

export function normalizeProviderResult(item, provider) {
  if (!item || typeof item !== 'object' || Array.isArray(item)) {
    throw new TypeError('provider result must be an object');
  }
  if (typeof provider !== 'string' || !provider.trim()) {
    throw new TypeError('provider must be a non-empty string');
  }
  if (typeof item.title !== 'string' || typeof item.url !== 'string') {
    throw new TypeError('provider result requires string title and url');
  }
  let url;
  try {
    url = new URL(item.url);
  } catch {
    throw new TypeError('provider result url must be absolute HTTP(S)');
  }
  if (!['http:', 'https:'].includes(url.protocol)) {
    throw new TypeError('provider result url must be absolute HTTP(S)');
  }
  if (item.snippet != null && typeof item.snippet !== 'string') {
    throw new TypeError('provider result snippet must be a string when present');
  }
  if (item.source != null && typeof item.source !== 'string') {
    throw new TypeError('provider result source must be a string when present');
  }
  if (item.claimed_date != null && typeof item.claimed_date !== 'string') {
    throw new TypeError('provider result claimed_date must be a string when present');
  }
  return Object.freeze({
    title: item.title,
    url: url.href,
    snippet: item.snippet ?? '',
    source: item.source ?? url.hostname,
    claimed_date: item.claimed_date ?? null,
    provider: provider.trim(),
    date_status: item.claimed_date ? 'claimed' : 'unknown',
  });
}

export function classifyClaimedDate(claimedDate) {
  return typeof claimedDate === 'string' && claimedDate.trim() ? 'claimed' : 'unknown';
}

export function providerCacheKey({ query, mode = 'general', timeWindow = null }) {
  if (typeof query !== 'string' || !query.trim()) throw new TypeError('query must be non-empty');
  if (typeof mode !== 'string' || !mode.trim()) throw new TypeError('mode must be non-empty');
  return JSON.stringify([query.trim().normalize('NFKC').replace(/\s+/gu, ' '), mode.trim(), timeWindow]);
}

export function providerCacheTtlMs(mode, timeWindow = null) {
  if (mode === 'strict' && timeWindow === 'day') return 60 * 60 * 1000;
  if (mode === 'news') return 2 * 60 * 60 * 1000;
  return DAY_MS;
}

export function cacheEntryIsFresh(entry, now = Date.now()) {
  return Boolean(entry && Number.isFinite(entry.createdAt) && Number.isFinite(entry.ttlMs) &&
    entry.createdAt <= now && now < entry.createdAt + entry.ttlMs);
}

function utcDay(now) {
  return new Date(now).toISOString().slice(0, 10);
}

function utcMonth(now) {
  return new Date(now).toISOString().slice(0, 7);
}

function cents(value, label) {
  if (!Number.isSafeInteger(value) || value < 0) throw new TypeError(`${label} must be a non-negative integer number of cents`);
  return value;
}

function requiresPaidEstimate(provider) {
  return provider === 'aliyun' || provider === 'tencent';
}

export function createBudgetLedger({
  limits = DEFAULT_PROVIDER_LIMITS,
  globalMonthlyCents = DEFAULT_GLOBAL_MONTHLY_CENTS,
  now = () => Date.now(),
} = {}) {
  const globalCap = cents(globalMonthlyCents, 'globalMonthlyCents');
  const usage = new Map();
  let globalMonth = null;
  let globalSpent = 0;

  function period(provider, timestamp) {
    const day = utcDay(timestamp);
    const month = utcMonth(timestamp);
    let state = usage.get(provider);
    if (!state) {
      state = { day, month, dailyCalls: 0, monthlyCalls: 0, monthlyCents: 0 };
      usage.set(provider, state);
    }
    if (state.day !== day) {
      state.day = day;
      state.dailyCalls = 0;
    }
    if (state.month !== month) {
      state.month = month;
      state.monthlyCalls = 0;
      state.monthlyCents = 0;
    }
    if (globalMonth !== month) {
      globalMonth = month;
      globalSpent = 0;
    }
    return state;
  }

  return Object.freeze({
    reserve(provider, estimatedCents) {
      if (typeof provider !== 'string' || !provider.trim()) throw new TypeError('provider must be non-empty');
      const name = provider.trim();
      const cost = cents(estimatedCents ?? (requiresPaidEstimate(name) ? undefined : 0), 'estimatedCents');
      if (requiresPaidEstimate(name) && cost === 0) {
        throw new TypeError('paid providers require a positive estimatedCents reservation');
      }
      const limit = limits[name];
      if (!limit) return { allowed: false, reason: 'provider_unconfigured' };
      const timestamp = now();
      if (!Number.isFinite(timestamp)) throw new TypeError('budget clock must return a finite timestamp');
      const state = period(name, timestamp);
      const dailyCap = limit.dailyCalls ?? Infinity;
      const providerCap = cents(limit.monthlyCents, `${name}.monthlyCents`);
      if (state.dailyCalls + 1 > dailyCap || state.monthlyCalls + 1 > (limit.monthlyCalls ?? Infinity) ||
          state.monthlyCents + cost > providerCap || globalSpent + cost > globalCap) {
        return { allowed: false, reason: 'budget_exhausted' };
      }
      state.dailyCalls += 1;
      state.monthlyCalls += 1;
      state.monthlyCents += cost;
      globalSpent += cost;
      return { allowed: true, dayCalls: state.dailyCalls, providerMonthlyCents: state.monthlyCents, globalMonthlyCents: globalSpent };
    },
    snapshot() {
      const timestamp = now();
      if (!Number.isFinite(timestamp)) throw new TypeError('budget clock must return a finite timestamp');
      period('', timestamp);
      return Object.freeze({
        month: globalMonth,
        globalMonthlyCents: globalSpent,
        providers: Object.freeze(Object.fromEntries([...usage].filter(([name]) => name).map(([name, state]) => [name, Object.freeze({ ...state })]))),
      });
    },
  });
}

export async function runOrderedFallback({ providers, query, budget, estimateCostCents }) {
  if (!Array.isArray(providers) || !budget || typeof budget.reserve !== 'function') {
    throw new TypeError('providers and a budget ledger are required');
  }
  if (estimateCostCents !== undefined && typeof estimateCostCents !== 'function') {
    throw new TypeError('estimateCostCents must be a function when provided');
  }
  const attempts = [];
  for (const provider of providers) {
    if (!provider || typeof provider.name !== 'string' || typeof provider.search !== 'function') {
      throw new TypeError('each provider requires a name and search function');
    }
    if (provider.enabled === false) {
      attempts.push({ provider: provider.name, status: 'provider_unconfigured' });
      continue;
    }
    const name = provider.name.trim();
    const estimate = estimateCostCents?.(name);
    if (requiresPaidEstimate(name) && (estimate == null || estimate === 0)) {
      attempts.push({ provider: provider.name, status: 'cost_estimate_required' });
      continue;
    }
    // Configuration/clock errors are explicit; only search failures trigger fallback.
    const reservation = budget.reserve(provider.name, estimate);
    if (!reservation.allowed) {
      attempts.push({ provider: provider.name, status: reservation.reason });
      continue;
    }
    try {
      const results = await provider.search(query);
      if (!Array.isArray(results)) throw new TypeError('provider search must return an array');
      const normalized = results.map(item => normalizeProviderResult(item, provider.name));
      attempts.push({ provider: provider.name, status: normalized.length ? 'success' : 'empty' });
      if (normalized.length) return { results: normalized, attempts };
    } catch {
      attempts.push({ provider: provider.name, status: 'error' });
    }
  }
  return { results: [], attempts };
}
