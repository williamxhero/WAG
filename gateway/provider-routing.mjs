import { evaluateIndexedEvidence, evaluateSpec82Evidence } from './spec82-evidence.mjs';
import { reciprocalRankScore } from './spec82-rrf.mjs';
import { publisherReprints, TIER_WEIGHT } from './spec82-reprint-fusion.mjs';
import { resolveNewsWindow, evaluateVerifiedStatus } from './news-verified.mjs';
import { normalizeUrlForDedup, filterLowQualityResults } from './evidence-metadata.mjs';
import { createBudgetedProviderSearch, createPersistentBudgetLedger, isSharedBudgetFailure } from './provider-budget.mjs';
import { isTencentResponseVersion, projectProviderDiagnostic } from './provider-contract.mjs';
import { createProviderHttpTransport } from './provider-http-transport.mjs';
import { createProviderAdapter } from './provider-adapters.mjs';
import { lstatSync, realpathSync, openSync, fstatSync, readSync, closeSync, constants } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import path from 'node:path';

export const PROVIDER_BUDGET_PATH = '/data/web-access-gateway/data/provider-budget/budget.sqlite';
export const PROVIDER_SECRET_PATH = '/data/web-access-gateway/secrets/search-providers.env';
const NAMES = ['baidu', 'aliyun', 'tencent'];

function abortable(operation, signal) {
  return new Promise((resolve, reject) => {
    const abort = () => reject(Object.assign(new Error('Search deadline exceeded'), { kind: 'timeout' }));
    if (signal.aborted) { abort(); return; }
    signal.addEventListener('abort', abort, { once: true });
    Promise.resolve().then(() => { signal.throwIfAborted(); return operation(); }).then(resolve, reject)
      .finally(() => signal.removeEventListener('abort', abort));
  });
}

function privateDirectory(directory) {
  const info = lstatSync(directory);
  if (!info.isDirectory() || info.isSymbolicLink() || (process.platform !== 'win32' &&
      ((info.mode & 0o077) !== 0 || info.uid !== process.getuid()))) throw new Error('unsafe provider directory');
}

// Explicit operator-only initialization: private pre-existing parent, exclusive create, no provider construction.
export function initializeSearchProviderBudget({ databasePath = PROVIDER_BUDGET_PATH, now = Date.now } = {}) {
  privateDirectory(path.dirname(databasePath));
  const budget = createPersistentBudgetLedger({ databasePath, initialize: true, now });
  try { return budget.snapshot(); } finally { budget.close(); }
}

export function readClosedProviderMonth(month, { databasePath = PROVIDER_BUDGET_PATH, now = Date.now } = {}) {
  privateDirectory(path.dirname(databasePath));
  const ledger = createPersistentBudgetLedger({ databasePath, now,
    openDatabase: filename => new DatabaseSync(filename, { readOnly: true }) });
  try { return ledger.closedMonth(month); } finally { ledger.close(); }
}

const CREDENTIAL_KEYS = ['APPBUILDER_API_KEY', 'IQS_API_KEY', 'TENCENTCLOUD_SECRET_ID', 'TENCENTCLOUD_SECRET_KEY'];
const CREDENTIAL_FIELDS = { baidu: ['APPBUILDER_API_KEY'], aliyun: ['IQS_API_KEY'], tencent: ['TENCENTCLOUD_SECRET_ID', 'TENCENTCLOUD_SECRET_KEY'] };

export function loadProviderCredentials(filename) {
  const parent = path.dirname(filename);
  const directory = lstatSync(parent);
  if (!directory.isDirectory() || directory.isSymbolicLink() || realpathSync(parent) !== path.resolve(parent) ||
      (process.platform !== 'win32' && ((directory.mode & 0o022) !== 0 || directory.uid !== process.getuid()))) throw new Error('provider_configuration_error');
  const info = lstatSync(filename);
  if (!info.isFile() || info.isSymbolicLink() || info.nlink !== 1 || info.size > 16384 ||
      (process.platform !== 'win32' && ((info.mode & 0o077) !== 0 || info.uid !== process.getuid()))) throw new Error('provider_configuration_error');
  let handle;
  let bytes;
  try {
    handle = openSync(filename, constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0));
    const opened = fstatSync(handle);
    if (opened.dev !== info.dev || opened.ino !== info.ino || opened.size !== info.size) throw new Error('provider_configuration_error');
    bytes = Buffer.alloc(16385);
    let offset = 0;
    while (offset < bytes.length) {
      const count = readSync(handle, bytes, offset, bytes.length - offset, null);
      if (!count) break;
      offset += count;
    }
    if (offset > 16384) throw new Error('provider_configuration_error');
    bytes = bytes.subarray(0, offset);
  } finally { if (handle !== undefined) closeSync(handle); }
  const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  const values = {};
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim() || /^\s*#/.test(line)) continue;
    const match = /^\s*([A-Z][A-Z0-9_]*)\s*=\s*(.*?)\s*$/.exec(line);
    if (!match) throw new Error('provider_configuration_error');
    const [, key, raw] = match;
    if (!CREDENTIAL_KEYS.includes(key)) continue;
    if (Object.hasOwn(values, key)) throw new Error('provider_configuration_error');
    const value = raw.startsWith('"') || raw.startsWith("'") ? raw.slice(1, -1) : raw;
    if ((raw.startsWith('"') || raw.startsWith("'")) && raw.at(-1) !== raw[0]) throw new Error('provider_configuration_error');
    if (!/^[\x21-\x7e]{1,4096}$/.test(value) || /[\s$`\\;"']/.test(value)) throw new Error('provider_configuration_error');
    values[key] = value;
  }
  return Object.freeze(values);
}

// Match the release projection. Operators register exact HTTPS hosts, never
// search-engine labels, URL substrings, or a tier supplied by a caller.
function sourceTierLookup(raw, policy) {
  if (raw === undefined) return () => undefined;
  const hosts = new Map();
  const invalid = () => { throw new TypeError('invalid search source tiers'); };
  if (policy !== 'spec82_page_only' || typeof raw !== 'string' || raw.length > 16384) invalid();
  for (const entry of raw.split(',')) {
    const match = /^([a-z0-9.-]{1,253}):(T[1-5])$/.exec(entry);
    if (!match || hosts.has(match[1])) invalid();
    const labels = match[1].split('.');
    if (labels.length < 2 || !/^[a-z]{2,63}$/.test(labels.at(-1)) ||
        labels.some(label => !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))) invalid();
    hosts.set(match[1], match[2]);
  }
  return value => {
    let url;
    try { url = new URL(value); } catch { return undefined; }
    if (url.protocol === 'https:' && !url.username && !url.password && !url.port) return hosts.get(url.hostname);
  };
}

// Paths and request are trusted test dependencies, never environment/CLI controls.
export function createSearchProviderRuntime({ env = process.env, databasePath = PROVIDER_BUDGET_PATH, secretPath = PROVIDER_SECRET_PATH, now = Date.now, request } = {}) {
  const credentialsEnv = { ...env };
  const controlErrors = [];
  const validFlag = key => env[key] === undefined || ['0', '1'].includes(env[key]);
  const maxCandidates = env.WAG_SEARCH_PAGE_MAX_CANDIDATES === undefined ? 20 : Number(env.WAG_SEARCH_PAGE_MAX_CANDIDATES);
  const pageTimeoutMs = env.WAG_SEARCH_PAGE_TIMEOUT_MS === undefined ? 10000 : Number(env.WAG_SEARCH_PAGE_TIMEOUT_MS);
  const limitsValid = [env.WAG_SEARCH_PAGE_MAX_CANDIDATES, env.WAG_SEARCH_PAGE_TIMEOUT_MS].every(value => value === undefined || /^[1-9][0-9]*$/.test(value)) &&
    Number.isInteger(maxCandidates) && maxCandidates >= 10 && maxCandidates <= 20 && Number.isInteger(pageTimeoutMs) && pageTimeoutMs >= 1 && pageTimeoutMs <= 10000;
  if (!limitsValid) controlErrors.push('page_limits_invalid');
  if (!validFlag('WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED')) controlErrors.push('tariff_confirmation_invalid');
  if (env.WAG_SEARCH_EVIDENCE_POLICY !== undefined && !['spec78_legacy', 'spec82_page_only'].includes(env.WAG_SEARCH_EVIDENCE_POLICY)) controlErrors.push('evidence_policy_invalid');
  const needFile = NAMES.filter(name => !controlErrors.length && validFlag(`WAG_SEARCH_${name.toUpperCase()}_ENABLED`) && env[`WAG_SEARCH_${name.toUpperCase()}_ENABLED`] === '1' &&
    CREDENTIAL_FIELDS[name].some(key => !Object.hasOwn(env, key)));
  let fileFailed = false;
  if (needFile.length) {
    try { for (const [key, value] of Object.entries(loadProviderCredentials(secretPath))) if (!Object.hasOwn(env, key)) credentialsEnv[key] = value; }
    catch { fileFailed = true; }
  }
  const evidencePolicy = env.WAG_SEARCH_EVIDENCE_POLICY === 'spec82_page_only' ? 'spec82_page_only' : 'spec78_legacy';
  const sourceTier = sourceTierLookup(env.WAG_SEARCH_SOURCE_TIERS, evidencePolicy);
  const unavailable = {};
  const configured = [];
  const costs = {};
  for (const name of NAMES) {
    if (!validFlag(`WAG_SEARCH_${name.toUpperCase()}_ENABLED`) || controlErrors.length) { unavailable[name] = 'provider_configuration_error'; continue; }
    if (env[`WAG_SEARCH_${name.toUpperCase()}_ENABLED`] !== '1') { unavailable[name] = 'provider_unconfigured'; continue; }
    if (fileFailed && needFile.includes(name)) { unavailable[name] = 'provider_configuration_error'; continue; }
    const credentials = name === 'tencent' ? { secretId: credentialsEnv.TENCENTCLOUD_SECRET_ID, secretKey: credentialsEnv.TENCENTCLOUD_SECRET_KEY }
      : { apiKey: credentialsEnv[name === 'baidu' ? 'APPBUILDER_API_KEY' : 'IQS_API_KEY'] };
    if (Object.values(credentials).some(value => typeof value !== 'string' || !value)) { unavailable[name] = 'provider_unconfigured'; continue; }
    try {
      const tariff = name === 'baidu' ? { confirmed: env.WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED === '1', freeQuotaOnly: true }
        : { confirmed: env.WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED === '1', version: name === 'aliyun' ? 'CNLiteBasic' : 'documented-max', costCents: name === 'aliyun' ? 1 : 3 };
      const nativeTransport = createProviderHttpTransport({ name, credentials, tariff, now, ...(request ? { request } : {}) });
      let currentSignal;
      const transport = Object.freeze(Object.assign(input => nativeTransport({ ...input,
        signal: currentSignal ? AbortSignal.any([input.signal, currentSignal]) : input.signal }), { estimatedCostCents: nativeTransport.estimatedCostCents }));
      costs[name] = transport.estimatedCostCents;
      const adapter = createProviderAdapter({ name, enabled: true, transport, ...(name === 'tencent' ? { site: 'mp.weixin.qq.com',
        tencentCostPolicy: Object.freeze({ transport, version: 'documented-max', costCents: transport.estimatedCostCents }) } : {}) });
      configured.push(Object.freeze({ name, enabled: true, cacheIdentity: input => adapter.cacheIdentity(input),
        get posteriorVersion() { return adapter.posteriorVersion; },
        async search(input) { currentSignal = input.signal; try { return await adapter.search(input); } finally { currentSignal = undefined; } } }));
    } catch { unavailable[name] = 'provider_configuration_error'; }
  }
  let budget;
  if (configured.length) {
    try { privateDirectory(path.dirname(databasePath)); budget = createPersistentBudgetLedger({ databasePath, now }); }
    catch { for (const provider of configured) unavailable[provider.name] = 'budget_storage_error'; }
  }
  const router = createProviderRouting({ providers: budget ? configured : [], budget, now, sourceTier,
    unavailable, estimateCostCents: name => costs[name], maxCandidates: limitsValid ? maxCandidates : 20,
    pageTimeoutMs: limitsValid ? pageTimeoutMs : 10000 });
  return Object.freeze({ evidencePolicy, active: NAMES.some(name => env[`WAG_SEARCH_${name.toUpperCase()}_ENABLED`] === '1'),
    search: input => router.search(input), dispatch: input => router.dispatch(input),
    snapshot: () => { try { return budget?.snapshot() ?? null; } catch { return null; } }, close: () => budget?.close() });
}

export function createProviderRouting({ now = Date.now, providers = [], budget, estimateCostCents, unavailable = {}, sourceTier,
  maxCandidates = 20, pageTimeoutMs = 10000 } = {}, dependencies = {}) {
  // Construction-only PAGE dependencies; caller/provider deadlines keep their native clock.
  const pageWork = Object.hasOwn(dependencies, 'pageWork') ? dependencies.pageWork : {
    now: () => performance.now(), setTimeout: (callback, delay) => setTimeout(callback, delay), clearTimeout: timer => clearTimeout(timer),
  };
  if (!pageWork || ['now', 'setTimeout', 'clearTimeout'].some(key => typeof pageWork[key] !== 'function')) throw new TypeError('invalid page work dependencies');
  if (!Number.isInteger(maxCandidates) || maxCandidates < 10 || maxCandidates > 20 ||
      !Number.isInteger(pageTimeoutMs) || pageTimeoutMs < 1 || pageTimeoutMs > 10000) throw new TypeError('invalid page limits');
  const costs = Object.fromEntries(providers.map(provider => {
    const cost = estimateCostCents?.(provider.name) ?? { baidu: 0, aliyun: 1 }[provider.name];
    if (provider.enabled !== false && (!Number.isSafeInteger(cost) || cost < ({ baidu: 0, aliyun: 1, tencent: 3 }[provider.name]) ||
        (provider.name === 'baidu' && cost !== 0))) throw new TypeError('invalid frozen provider estimate');
    return [provider.name, cost];
  }));
  Object.freeze(costs);
  const adapters = new Map(providers.map(provider => [provider.name, provider]));
  if (adapters.size !== providers.length) throw new TypeError('duplicate providers');
  const available = name => adapters.has(name) && adapters.get(name).enabled !== false;
  const hasStrictFallback = available('baidu') || available('aliyun');
  const hasWechatFallback = available('tencent');
  const dispatchers = new Map(providers.map(provider => [provider.name,
    createBudgetedProviderSearch({ providers: [provider], budget, now, estimateCostCents: name => costs[name] })]));
  const pageCache = new Map();
  const inFlight = new Map();
  let serial = Promise.resolve();
  function snapshot() { try { return budget?.snapshot() ?? null; } catch { return null; } }
  function emptyResult(provider, status) {
    return { results: [], attempts: [{ provider, status }], posterior_version: null,
      provider_budget: status === 'timeout' ? null : snapshot() };
  }
  function expireWaiters(entry) {
    for (const waiter of entry.waiters) {
      if (performance.now() >= waiter.deadlineAt) waiter.expire();
    }
  }
  function createFlight(key, provider, input) {
    const controller = new AbortController();
    const entry = { controller, waiters: new Set(), operation: null, started: false };
    function latestDeadline() {
      let latest = -Infinity;
      for (const waiter of entry.waiters) latest = Math.max(latest, waiter.deadlineAt);
      return latest;
    }
    const dispatcher = dispatchers.get(provider);
    entry.operation = serial.then(async () => {
      expireWaiters(entry);
      if (entry.waiters.size === 0 || controller.signal.aborted) return emptyResult(provider, 'timeout');
      entry.started = true;
      // Attribute a shared charge once, to the first live waiter at dispatch.
      // Its own timeout must not transfer the charge to a later joiner.
      const owner = entry.waiters.values().next().value;
      owner.reservedCents = undefined; // Unknown until the ledger returns or the cache hits.
      const providerDeadline = performance.now() + 5000;
      try {
        const result = await dispatcher({ ...input, signal: AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]) }, {
          deadlineAt: Math.min(providerDeadline, latestDeadline()),
          onReservation: cents => { owner.reservedCents = cents; },
          canAccept: () => performance.now() < Math.min(providerDeadline, latestDeadline()),
        });
        const version = adapters.get(provider).posteriorVersion;
        const attempts = result.attempts.map(attempt => {
          const { diagnostic: incoming, ...fields } = attempt;
          const diagnostic = provider === 'tencent' ? projectProviderDiagnostic(incoming) : null;
          return { ...fields, ...(diagnostic ? { diagnostic } : {}) };
        });
        return { ...result, attempts,
          posterior_version: result.attempts.some(item => item.status === 'success') &&
          isTencentResponseVersion(version) ? version : null,
          provider_budget: controller.signal.aborted || performance.now() >= latestDeadline() ? null : snapshot() };
      } catch (error) { return emptyResult(provider, error.kind === 'budget_clock_regression' ? error.kind : 'budget_storage_error'); }
    }).finally(() => {
      if (inFlight.get(key) === entry) inFlight.delete(key);
    });
    inFlight.set(key, entry);
    serial = entry.operation.then(() => {}, () => {});
    return entry;
  }
  function waitForFlight(entry, callerSignal, provider, deadlineAt) {
    if (callerSignal?.aborted || performance.now() >= deadlineAt) return Promise.resolve(emptyResult(provider, 'timeout'));
    const waiter = { deadlineAt, expire: null, reservedCents: 0 };
    entry.waiters.add(waiter);
    return new Promise(resolve => {
      let settled = false;
      let timer;
      const finish = value => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        entry.waiters.delete(waiter);
        callerSignal?.removeEventListener('abort', abort);
        resolve({ ...value, reserved_cents: waiter.reservedCents ?? value.reserved_cents });
      };
      const abort = () => {
        if (settled) return;
        entry.waiters.delete(waiter);
        if (entry.waiters.size === 0) entry.controller.abort();
        finish(emptyResult(provider, 'timeout'));
      };
      waiter.expire = abort;
      callerSignal?.addEventListener('abort', abort, { once: true });
      const checkDeadline = () => {
        const remaining = Math.ceil(deadlineAt - performance.now());
        if (remaining <= 0) abort();
        else if (Number.isFinite(remaining)) timer = setTimeout(checkDeadline, Math.min(remaining, 2147483647));
      };
      checkDeadline();
      entry.operation.then(result => {
        if (performance.now() >= deadlineAt) abort();
        else finish(result);
      }, () => finish(emptyResult(provider, 'transport_error')));
    });
  }
  async function dispatchOne({ provider, signal: callerSignal, deadlineAt = performance.now() + 30000, ...input }) {
    const dispatcher = dispatchers.get(provider);
    if (!dispatcher) return emptyResult(provider, unavailable[provider] ?? 'provider_unconfigured');
    if (callerSignal?.aborted || !(performance.now() < deadlineAt)) return emptyResult(provider, 'timeout');
    const key = adapters.get(provider).cacheIdentity(input).key;
    let entry = inFlight.get(key);
    // Timers can lag behind a synchronous ledger operation. A fresh caller
    // cannot extend the cache lifetime of an already abandoned response.
    if (entry?.started) expireWaiters(entry);
    if (!entry || (entry.started && entry.controller.signal.aborted)) {
      if (!entry && inFlight.size >= 64) return emptyResult(provider, 'provider_capacity_exhausted');
      entry = createFlight(key, provider, input);
    }
    if (entry.controller.signal.aborted) return emptyResult(provider, 'timeout');
    return waitForFlight(entry, callerSignal, provider, deadlineAt);
  }
  return Object.freeze({
    dispatch: dispatchOne,
    async search({ input, results, signal: callerSignal, deadlineAt = performance.now() + 30000, verifyPage, strict = false, evidencePolicy = 'spec82_page_only', sourceFailures = [], candidateOnly = false }) {
      const signal = callerSignal ?? AbortSignal.timeout(30000);
      const evaluatedAt = now();
      const checkedAt = new Date(evaluatedAt).toISOString();
      const window = resolveNewsWindow({ window: input.news_window ?? 'rolling_24h', now: evaluatedAt });
      const days = { week: 7, month: 31, year: 366 }[input.time_range];
      // In verified news, week guides discovery while news_window governs publication proof.
      if (days && !(input.time_range === 'week' && input.news_mode === 'verified')) {
        window.window = 'rolling_24h';
        window.window_timezone = 'UTC';
        window.window_date = null;
        window.start = new Date(evaluatedAt - days * 86400000).toISOString();
      }
      const candidates = new Map();
      const ranks = new Map();
      const datedArticles = new Map();
      const evaluated = new Map();
      const attempts = [];
      let reads = 0;
      let pageRemainingMs = pageTimeoutMs;
      let pageStopped = false;
      const pageLimit = strict ? Math.min(maxCandidates, input.news_max_reads ?? maxCandidates) : 20;
      const readFailures = [];
      const bindingFailures = [];
      const wechat = input.wechat_intent === true || /公众号|微信文章|\bwechat\b/i.test(input.query) ||
        /(?:^|[\s"'(（，。])(?:site:|https?:\/\/)?mp\.weixin\.qq\.com(?=$|[\s/"')），。])/i.test(input.query);
      function merge(items, provider, limit = 20) {
        const positions = new Map();
        for (const item of items) {
          const provenance = provider === 'searxng' && item.provider === 'gdelt' ? 'gdelt' : provider;
          const position = (positions.get(provenance) ?? 0) + 1;
          positions.set(provenance, position);
          const key = normalizeUrlForDedup(item.url);
          const existing = candidates.get(key);
          if (existing) {
            if (!existing.providers.includes(provenance)) existing.providers.push(provenance);
          } else if (candidates.size < limit) {
            candidates.set(key, { ...item, provider: provenance, providers: [provenance] });
            ranks.set(key, new Map());
          } else continue;
          if (!ranks.get(key).has(provenance)) ranks.get(key).set(provenance, position);
        }
      }
      async function evaluate() {
        if (strict && pageStopped) return;
        const pending = [...candidates].filter(([key]) => !evaluated.has(key));
        const controller = new AbortController();
        const pageSignal = AbortSignal.any([signal, controller.signal]);
        function pageBinding(page, candidate) {
          const requested = candidate.url;
          const sourceUrl = page?.source?.url;
          const finalUrl = page?.final_url ?? sourceUrl;
          if (typeof sourceUrl !== 'string' || typeof finalUrl !== 'string' ||
              !/^https?:\/\//i.test(sourceUrl) || !/^https?:\/\//i.test(finalUrl) || sourceUrl !== finalUrl ||
              (normalizeUrlForDedup(finalUrl) !== normalizeUrlForDedup(requested) &&
                !(page?.redirect_validated === true && page?.requested_url &&
                  normalizeUrlForDedup(page.requested_url) === normalizeUrlForDedup(requested)))) {
            bindingFailures.push({ url: requested, code: 'page_identity_mismatch' });
            return null;
          }
          const canonical = page.source?.canonical_url;
          const jsonLdPublication = [...(page.publication_candidates ?? []), ...(page.temporal_evidence ?? []), ...(page.conflicts ?? [])]
            .some(item => item.kind === 'published_at' && /^html\.jsonld\[\d+\]\./.test(item.source ?? ''));
          // Extractor diagnostics retain date sources, not embedded entity ownership.
          // Only the trusted raw-HTML reader can attest JSON-LD publication identity.
          if (page.publication_identity_validated === false ||
              (jsonLdPublication && page.publication_identity_validated !== true) ||
              (canonical && normalizeUrlForDedup(canonical) !== normalizeUrlForDedup(finalUrl))) {
            bindingFailures.push({ url: requested, code: 'publication_identity_mismatch' });
            return null;
          }
          return { page, finalUrl };
        }
        const started = pageWork.now();
        const pageDeadline = Math.min(deadlineAt, started + pageRemainingMs);
        const stopPageWork = () => {
          // Timer delivery is terminal even if the elapsed debit would leave a residue.
          pageStopped = true;
          pageRemainingMs = 0;
          controller.abort();
        };
        const pageExpired = () => {
          if (pageStopped || pageWork.now() >= pageDeadline || performance.now() >= deadlineAt) stopPageWork();
          return pageSignal.aborted;
        };
        const timer = pageWork.setTimeout(stopPageWork, Math.max(1, pageDeadline - started));
        let index = 0;
        async function worker() {
          while (index < pending.length) {
            const [key, candidate] = pending[index++];
            let page = {};
            let failed = false;
            let attempted = false;
            if (strict && typeof verifyPage === 'function' && !pageExpired() && pageRemainingMs > 0) {
              const cacheKey = JSON.stringify([key, input.news_render ?? 'never']);
              const cached = pageCache.get(cacheKey);
              if (cached && cached.at <= now() && now() - cached.at < 7 * 86400000) { page = cached.page; attempted = true; }
              else if (reads < pageLimit) {
                pageCache.delete(cacheKey);
                reads++;
                attempted = true;
                try {
                  page = await abortable(() => {
                    pageExpired();
                    pageSignal.throwIfAborted();
                    return verifyPage(candidate, { signal: pageSignal, render: input.news_render ?? 'never' });
                  }, pageSignal);
                  pageExpired();
                  pageSignal.throwIfAborted();
                  if (!pageBinding(page, candidate)) page = {};
                  if (!pageSignal.aborted && page.source?.url && Buffer.byteLength(JSON.stringify(page)) <= 262144) {
                    if (pageCache.size >= 100) pageCache.delete(pageCache.keys().next().value);
                    pageCache.set(cacheKey, { page: JSON.parse(JSON.stringify(page)), at: now() });
                  }
                } catch {
                  page = {};
                  failed = true;
                  readFailures.push({ url: candidate.url, error_kind: pageSignal.aborted ? 'timeout' : 'read_error', error_code: null });
                }
              }
            }
            const evaluatePage = evidencePolicy === 'spec82_page_only' ? evaluateIndexedEvidence : evaluateSpec82Evidence;
            const evidence = evaluatePage(page, window, { auxiliary: candidate.temporal_evidence, checked_at: checkedAt });
            if (strict && evidencePolicy === 'spec82_page_only' && page.fingerprint && page.source?.url) {
              const calendar = evaluateIndexedEvidence(page, resolveNewsWindow({ now: evaluatedAt, window: 'calendar_today' }));
              if (['verified', 'out_of_window'].includes(calendar.status)) {
                datedArticles.set(key, { fingerprint: page.fingerprint,
                  time: Date.parse(calendar.published_at ?? calendar.published_on + 'T00:00:00+08:00') });
              }
            }
            if (evidencePolicy === 'spec78_legacy') {
              evaluated.set(key, { ...candidate, policy: evidencePolicy, date_level: evidence.evidence_level,
                state: candidate.news_evidence?.status ?? evidence.status });
              continue;
            }
            evaluated.set(key, { ...candidate, content: candidate.content.replace(/^\[WAG publisher [^\n]*\]\n/, ''),
              ...(page.source?.url ? { final_url: page.final_url ?? page.source.url, source: { ...candidate.source, ...page.source } } : {}),
              date_level: evidence.evidence_level, state: failed ? 'read_failure' : evidence.status,
              policy: 'spec82_page_only', spec82_evidence: evidence, published_at: evidence.published_at,
              published_on: evidence.published_on, precision: evidence.precision,
              ...(input.news_mode === 'verified' ? { news_evidence: {
                status: failed ? 'read_failure' : !attempted ? 'unread' : evidence.status === 'out_of_window' ? 'stale' : evidence.status === 'claimed' ? 'unknown' : evidence.status,
                source_kind: ['E1', 'E2'].includes(evidence.evidence_level) ? 'page_publisher' : 'none', source: evidence.source,
                verified_eligible: ['E1', 'E2'].includes(evidence.evidence_level), published_at: evidence.published_at,
                published_on: evidence.published_on, precision: evidence.precision, evidence_url: evidence.evidence_url,
                checked_at: checkedAt, conflict_count: evidence.conflict_count } } : {}),
              ...(input.time_range ? { time_range_status: evidence.status === 'verified' ? 'within' : evidence.status === 'out_of_window' ? 'outside' : 'unverified' } : {}) });
          }
        }
        try { await Promise.all([worker(), worker()]); }
        finally {
          pageWork.clearTimeout(timer);
          if (strict) {
            pageRemainingMs = pageStopped ? 0 : Math.max(0, pageRemainingMs - (pageWork.now() - started));
            if (pageRemainingMs === 0) stopPageWork();
          }
        }
      }
      function fusedResults() {
        const unique = new Map();
        const finalRanks = new Map();
        const fingerprints = new Map();
        const publicationTimes = new Map();
        // Keep discovery order for equal scores regardless of publisher read timing.
        for (const requested of candidates.keys()) {
          const item = evaluated.get(requested);
          if (!item) continue;
          const key = normalizeUrlForDedup(item.final_url ?? item.url);
          if (!finalRanks.has(key)) finalRanks.set(key, new Map());
          const best = finalRanks.get(key);
          for (const [source, rank] of ranks.get(requested)) {
            best.set(source, Math.min(rank, best.get(source) ?? Infinity));
          }
          const previous = unique.get(key);
          const article = datedArticles.get(requested);
          if (article && article.time < (publicationTimes.get(key) ?? Infinity)) {
            fingerprints.set(key, article.fingerprint);
            publicationTimes.set(key, article.time);
          }
          if (!previous) {
            // URL coalescing alone does not establish a reprint cluster.
            unique.set(key, { ...item, url: item.final_url ?? item.url, cluster_representative: false,
              requested_urls: [item.url], providers: [...item.providers] });
          } else {
            if (!previous.requested_urls.includes(item.url)) previous.requested_urls.push(item.url);
            previous.providers = [...new Set([...previous.providers, ...item.providers])];
            if (previous.published_at !== item.published_at || previous.published_on !== item.published_on || previous.state !== item.state) {
              previous.state = 'unknown';
              previous.published_at = null;
              previous.published_on = null;
              previous.precision = null;
              previous.spec82_evidence = { ...previous.spec82_evidence, status: 'unknown', reason: 'conflicting_evidence' };
              if (previous.news_evidence) previous.news_evidence = { ...previous.news_evidence, status: 'unknown', verified_eligible: false,
                published_at: null, published_on: null, precision: null };
            }
          }
        }
        // Keep the oldest dated page's own evidence and attribution. A recent copy
        // cannot supply a better date, rank, or an extra independent publisher.
        for (const group of publisherReprints(fingerprints)) {
          const [original, ...copies] = group.sort((a, b) => publicationTimes.get(a) - publicationTimes.get(b));
          const result = unique.get(original);
          result.cluster_representative = true;
          result.spec82_evidence = { ...result.spec82_evidence, reprint_count: copies.length };
          for (const copy of copies) unique.delete(copy);
        }
        // A provider gets one vote per final article, even through multiple aliases.
        const scored = [...unique].map(([key, result]) => {
          const tier = evidencePolicy === 'spec82_page_only' && sourceTier?.(result.url);
          const score = [...finalRanks.get(key).values()].sort((a, b) => a - b)
            .reduce((sum, rank) => sum + reciprocalRankScore(rank), 0);
          if (tier) result.spec82_evidence = { ...result.spec82_evidence, source_tier: tier };
          return { result, score: tier ? score * TIER_WEIGHT[tier] : score };
        });
        return scored.sort((a, b) => b.score - a.score).map(entry => entry.result);
      }
      const verifiedCount = () => fusedResults().filter(item => item.state === 'verified').length;
      const ledgerFailed = () => attempts.some(item => isSharedBudgetFailure(item.status));
      async function dispatch(name) {
        if (ledgerFailed()) return;
        if (signal?.aborted || performance.now() >= deadlineAt) { attempts.push({ provider: name, status: 'timeout' }); return; }
        const dispatcher = dispatchers.get(name);
        if (!dispatcher) { attempts.push({ provider: name, status: unavailable[name] ?? 'provider_unconfigured' }); return; }
        if (candidates.size >= pageLimit || (strict && (pageStopped || pageRemainingMs <= 0 || typeof verifyPage !== 'function'))) {
          attempts.push({ provider: name, status: 'verification_budget_exhausted' }); return;
        }
        const response = await dispatchOne({ provider: name, query: input.query,
          mode: strict ? 'strict' : input.news_mode ? 'news' : 'general', timeWindow: input.time_range ?? (strict ? 'day' : null), signal, deadlineAt });
        attempts.push(...response.attempts.map(item => ({ ...item, ...(response.posterior_version ? { posterior_version: response.posterior_version } : {}) })));
        const items = response.results.map(item => ({ title: item.title, url: item.url, content: item.snippet,
          engine: null, category: null, retrieved_at: checkedAt, source: { url: item.url, host: new URL(item.url).hostname, search_engine: null },
          temporal_evidence: [...(item.claimed_date ? [{ kind: 'published_at', value: item.claimed_date, precision: 'instant', source: `provider.${name}.claimed_date` }] : []),
            { kind: 'retrieved_at', value: checkedAt, source: 'gateway.clock' }] }));
        // Leave room for enabled later providers without discarding an entire paid response.
        const forAliyun = name === 'baidu' && available('aliyun') ? Math.ceil(pageLimit / 4) : 0;
        const forTencent = name !== 'tencent' && wechat && hasWechatFallback ? 2 : 0;
        const share = strict ? Math.max(candidates.size + 1, pageLimit - forAliyun - forTencent) : pageLimit;
        merge(filterLowQualityResults(items).results, name, share);
        await evaluate();
      }
      // Reserve publisher reads only for fallbacks that can add candidates to this query.
      const reserveFallback = !candidateOnly && ((strict && hasStrictFallback) || (wechat && hasWechatFallback));
      // Cached publisher evidence uses candidate capacity but does not consume a new read.
      const initialLimit = strict && !candidateOnly ? maxCandidates : pageLimit;
      merge(results, 'searxng', reserveFallback ? Math.min(pageLimit, Math.max(1, Math.floor(pageLimit / 2))) : initialLimit);
      await evaluate();
      if (!candidateOnly) {
        if (candidates.size === 0 || (strict && verifiedCount() < 3)) await dispatch('baidu');
        if (strict && verifiedCount() < 3) await dispatch('aliyun');
        if (wechat) await dispatch('tencent');
      }
      const all = fusedResults();
      let providerBudget = null;
      try { providerBudget = budget?.snapshot() ?? null; } catch { /* Unknown is not zero. */ }
      // A provider's throttle permits independent fallback, but callers must
      // not replay this query or continue an automated sampling batch.
      const degraded = ledgerFailed() || attempts.some(item => item.status === 'rate_limited');
      return { ...(degraded ? { degraded: true, retryable: false } : {}),
        provider_budget: providerBudget, results: strict ? all.filter(item => item.state === 'verified') : all, evidence_policy: evidencePolicy, provider_attempts: attempts,
        ...(evidencePolicy === 'spec82_page_only' && input.time_range ? { time_range_enforced: verifiedCount() > 0 && (strict || all.every(item => item.state === 'verified')),
          time_range_note: strict ? 'Only publisher PAGE-proven results within the requested window are returned.' : 'Discovery dates are claims; no publisher PAGE verification was requested.' } : {}),
        ...(evidencePolicy === 'spec82_page_only' && input.news_mode === 'verified' ? { news_verification: {
          mode: 'verified', source: input.news_source ?? 'searxng', window: window.window, window_timezone: window.window_timezone,
          evaluated_at: checkedAt, time_range_is_discovery_hint: true, render: input.news_render ?? 'never',
          ...evaluateVerifiedStatus(all, { min_sources: input.news_min_sources ?? 2, candidate_count: all.length, read_attempts: reads,
            unread_count: all.filter(item => item.news_evidence.status === 'unread').length }),
          read_failures: readFailures, source_failures: sourceFailures } } : {}),
        page_verification: { candidate_count: candidates.size, read_attempts: reads, verified_count: verifiedCount(), read_failures: readFailures, binding_failures: bindingFailures } };
    },
  });
}
