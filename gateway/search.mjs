import { localDayRequest } from './local-index.mjs';
import { createProviderRouting } from './provider-routing.mjs';
import { filterLowQualityResults, normalizeSearchBatch, normalizeUrlForDedup, strictTimeRangeCompliance, timeRangeCompliance } from './evidence-metadata.mjs';
import { applyEnginePool, createEngineHealth, enginePoolConfig, failureClasses } from './engine-health.mjs';
import { evaluateResultEvidence, evaluateVerifiedStatus, normalizeNewsMode, normalizeVerifiedParams, resolveNewsWindow, aggregatePublisherEvidence } from './news-verified.mjs';
import { parseProtectionJson, parseSearchProtection, protectionReason, protectionRefusal } from './outbound-protection.mjs';
import { evaluateSpec82Evidence, verifiedPublisherPage } from './spec82-evidence.mjs';
import { inconsistentEnginePool } from './probe-response.mjs';

const searchParameters = ['categories', 'engines', 'language'];

// Share cooldown state across requests. Reviewed deployments retain source exclusions
// across restarts in the configured directory, independently of the native ledger.
const defaultEngineHealth = createEngineHealth(enginePoolConfig());

// This is a local routing bound, never a count of responsive providers.
export function generalDefaultCount(inventory, config = enginePoolConfig(), health = defaultEngineHealth) {
  if (!config.reviewedOnly) return undefined;
  const names = new Set(inventory.filter(engine => (engine.enabled === undefined || engine.enabled === true)
    && engine.categories.includes('general')).map(engine => engine.name));
  const selection = applyEnginePool({ layer: 'general', pools: { general: config.defaultGeneral }, health });
  return selection?.engines.filter(name => names.has(name)).length ?? 0;
}

export function buildSearchParams(input, { relaxed = false } = {}) {
  const params = new URLSearchParams({ q: input.query, format: 'json' });
  for (const key of searchParameters) if (input[key]) params.set(key, input[key]);
  // SearXNG unions categories with explicit engines, including engines in cooldown.
  if (input.engines && (isImageCategory(input.categories) || process.env.WAG_SEARCH_REVIEWED_ONLY === '1')) {
    params.delete('categories');
  }
  if (!relaxed && input.time_range) params.set('time_range', input.time_range);
  if (input.page) params.set('pageno', String(input.page));
  return params;
}

// Keep publication-date supply measurable without treating URL or retrieval dates as publication
// evidence. This is a diagnostic summary only and does not change ranking or acceptance gates.
export function publicationDateCoverage(results) {
  const rows = Array.isArray(results) ? results : [];
  const publishedAt = rows.filter(item => typeof item?.published_at === 'string' && item.published_at).length;
  const publishedOn = rows.filter(item => typeof item?.published_on === 'string' && item.published_on).length;
  const searchEngineClaims = rows.filter(item => Array.isArray(item?.temporal_evidence)
    && item.temporal_evidence.some(evidence => evidence?.kind === 'published_at'
      && (evidence.value || evidence.on) && typeof evidence?.source === 'string' && evidence.source.startsWith('searxng.result.'))).length;
  const pageVerified = rows.filter(item => {
    if (item?.spec82_evidence || item?.policy === 'spec82_page_only') return verifiedPublisherPage(item) !== null;
    const news = item?.news_evidence;
    return news?.status === 'verified' && news.source_kind === 'page_publisher'
      && news.verified_eligible === true && news.conflict_count === 0 && (news.published_at || news.published_on);
  }).length;
  return {
    total: rows.length,
    published_at: publishedAt,
    published_on: publishedOn,
    any_date: rows.filter(item => (typeof item?.published_at === 'string' && item.published_at)
      || (typeof item?.published_on === 'string' && item.published_on)).length,
    search_engine_claims: searchEngineClaims,
    page_verified: pageVerified,
  };
}

function searchError(message, kind, extra = {}) {
  const error = new Error(message);
  error.kind = kind;
  Object.assign(error, extra);
  return error;
}

// Result-quality filtering is on by default so callers see the intended behavior without extra
// wiring; it can be turned off per call (qualityFilter: false) or globally via the environment for
// operators who want the raw engine output.
function qualityFilterDefault() {
  const raw = String(process.env.WAG_SEARCH_QUALITY_FILTER ?? '').trim().toLowerCase();
  return !['0', 'false', 'off', 'no', 'disabled'].includes(raw);
}

function countReasons(filtered) {
  const reasons = {};
  for (const item of filtered) reasons[item.reason] = (reasons[item.reason] ?? 0) + 1;
  return reasons;
}

// ---------------------------------------------------------------------------------------------
// Opt-in news mode (SPEC issue #72)
//
// News mode is an explicit, opt-in *reordering* for news-category searches. It never drops or adds a
// result (recall is unchanged) and never touches the shared quality filter, the dedup normalizer or
// the normal-mode output. Its signals are explainable heuristics, not proof of relevance: a rule
// firing only says "this URL looks more or less like a directly usable news content page".
// ---------------------------------------------------------------------------------------------

const NEWS_CATEGORY = /(?:^|[\s,])(?:news)(?:$|[\s,])/i;
const IMAGE_CATEGORY = /(?:^|[\s,])(?:images?)(?:$|[\s,])/i;

// Auto opt-in: a caller that already asked SearXNG for the `news` category gets the news ranking.
export function isNewsCategory(categories) {
  return typeof categories === 'string' && NEWS_CATEGORY.test(categories);
}

export function isImageCategory(categories) {
  return typeof categories === 'string' && IMAGE_CATEGORY.test(categories);
}

// Native counts precede SearXNG deduplication. Each retained row must fit
// within its own producer's count, even in a partially successful search.
function checkProducers(rows, protection, images) {
  const remaining = new Map();
  for (const entry of protection.engines) {
    if (entry.status !== 'admitted' || entry.outcome !== 'ok' || (images ? entry.category !== 'images' : entry.category === 'images')
        || entry.deadline_exceeded || !(entry.result_count > 0)) continue;
    remaining.set(entry.engine, (remaining.get(entry.engine) ?? 0) + entry.result_count);
  }
  for (const row of rows) {
    const count = remaining.get(row?.engine);
    if (!count) throw protectionRefusal('provenance_error', protection);
    remaining.set(row.engine, count - 1);
  }
}

// Engine-pool layer for a request (SPEC #74 §2.1). A pinned `time_range` needs the strict layer, whose
// engines are the only ones that honour a window; otherwise a `news` category uses the news layer, and
// everything else the general layer. The layer only *takes effect* when its pool is configured.
export function selectEngineLayer(input = {}) {
  if (isImageCategory(input.categories)) return 'images';
  if (input.time_range) return 'strict';
  if (isNewsCategory(input.categories)) return 'news';
  return 'general';
}

// Query tokens without a tokenizer: latin/number runs are kept whole, and each CJK run is expanded
// into overlapping bigrams (Chinese has no word spaces). No alias dictionary is used, so a page whose
// title only carries a *different-language* name for the entity will not match.
export function newsQueryTerms(query) {
  const terms = new Set();
  const lower = String(query ?? '').toLowerCase();
  for (const match of lower.matchAll(/[a-z0-9][a-z0-9.+#_-]*/g)) terms.add(match[0]);
  for (const run of lower.match(/[\u3400-\u9fff]+/g) ?? []) {
    if (run.length === 1) { terms.add(run); continue; }
    for (let i = 0; i + 1 < run.length; i++) terms.add(run.slice(i, i + 2));
  }
  return terms;
}

function compactHanPairs(phrase) {
  if (!/^\p{Script=Han}{2,8}$/u.test(phrase)) return null;
  const chars = [...phrase];
  return [...new Set(chars.slice(1).map((char, index) => chars[index] + char))];
}

// A reference search can match individual characters of a longer entity name.
// Keep the provider's order within each group and never promote another source.
function rankHanReferences(results, phrase, filtered) {
  const pairs = compactHanPairs(phrase);
  const titles = [], mentions = [], other = [];
  const kept = results.filter(row => {
    if (row.engine !== 'grokipedia') return true;
    const title = String(row.title ?? '').trim();
    if (/^\p{Script=Han}\s*\((?:kanji|hanzi|chinese character)\)$/iu.test(title)) {
      filtered.push({ url: row.url, reason: 'single_character_entry' });
      return false;
    } else if (title.includes(phrase)) titles.push(row);
    else if (row.content.includes(phrase)) mentions.push(row);
    // Translated titles can have a matching snippet. Evaluate each field
    // independently so a title suffix cannot join with a snippet prefix.
    else if (pairs && ![title, row.content].some(text =>
      pairs.filter(pair => text.includes(pair)).length * 2 >= pairs.length)) {
      filtered.push({ url: row.url, reason: 'insufficient_reference_overlap' });
      return false;
    } else other.push(row);
    return true;
  });
  const references = [...titles, ...mentions, ...other];
  let index = 0;
  return kept.map(row => row.engine === 'grokipedia' ? references[index++] : row);
}

// Fynd snippets can quote an unrelated page containing the entire query.
// For short Han phrases require at least half the distinct adjacent pairs
// in the title. Preserve other engines and the order of surviving rows.
function filterFyndTitles(rows, phrase, filtered) {
  const pairs = compactHanPairs(phrase);
  if (!pairs) return rows;
  return rows.filter(row => {
    if (row.engine !== 'fynd') return true;
    // A templated advert can append the entire search phrase followed by
    // a literal dollar sign. Only count independent evidence in its title.
    const title = row.title ?? '';
    const suffix = /\s(\p{Script=Han}{2,8})[$＄]\s*$/u.exec(title);
    const evidence = suffix?.[1] === phrase ? title.slice(0, suffix.index) : title;
    const hits = pairs.filter(pair => evidence.includes(pair)).length;
    if (hits * 2 >= pairs.length) return true;
    filtered.push({ url: row.url, reason: 'insufficient_title_overlap' });
    return false;
  });
}

function resultUrl(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url : null;
  } catch {
    return null;
  }
}

const NEWS_INDEX_BASENAME = /^(?:index|default|home)\.[a-z0-9]{1,6}$/i;
const NEWS_WRAPPER_SEGMENT = /^(?:link|links|redirect|out|go|goto|jump|blm|video-page|url)$/i;
const NEWS_REDIRECT_PARAM = /^(?:url|u|target|redirect|redirect_uri|link|to|goto|r)$/i;
const NEWS_NAVIGATIONAL_SNIPPET = /^\s*link to /i;

// The explainable per-result score. Positive signals promote a directly usable content page; negative
// signals demote navigational wrappers, empty snippets and undated pages. The returned `reasons` are
// the explanation surfaced by `searchSearxng` under `news_ranking`.
export function scoreNewsRelevance(result, query) {
  const reasons = [];
  let score = 0;
  const url = resultUrl(result?.url);
  const segments = (url?.pathname ?? '').split('/').filter(Boolean);
  const root = segments.length === 0 || (segments.length === 1 && NEWS_INDEX_BASENAME.test(segments[0]));
  if (root) { score -= 5; reasons.push('navigational_root'); }
  else if (segments.length >= 2) { score += 1; reasons.push('article_path'); }

  const hasRedirectParam = url
    ? [...url.searchParams.keys()].some(key => NEWS_REDIRECT_PARAM.test(key) && /^https?:\/\//i.test(url.searchParams.get(key) ?? ''))
    : false;
  const wrapperSegment = segments.some(segment => NEWS_WRAPPER_SEGMENT.test(segment));
  if (hasRedirectParam || wrapperSegment) { score -= 3; reasons.push('redirect_wrapper'); }

  const content = String(result?.content ?? '');
  if (content === '') { score -= 4; reasons.push('empty_snippet'); }
  else if (NEWS_NAVIGATIONAL_SNIPPET.test(content)) { score -= 4; reasons.push('navigational_snippet'); }

  const evidence = Array.isArray(result?.temporal_evidence) ? result.temporal_evidence : [];
  const hasInstant = evidence.some(item => item.kind === 'published_at' && item.value);
  if (hasInstant) { score += 3; reasons.push('publisher_instant'); }
  else if (result?.published_on) { score += 1; reasons.push('dated'); }
  else { score -= 1; reasons.push('undated'); }

  const terms = newsQueryTerms(query);
  if (terms.size > 0) {
    const title = String(result?.title ?? '').toLowerCase();
    const body = content.toLowerCase();
    let titleHits = 0;
    let snippetHits = 0;
    for (const term of terms) {
      if (title.includes(term)) titleHits++;
      else if (body.includes(term)) snippetHits++;
    }
    if (titleHits > 0) { score += Math.min(titleHits, 3) * 2; reasons.push('title_match'); }
    else if (snippetHits > 0) { score += 1; reasons.push('snippet_match'); }
    else { score -= 1; reasons.push('no_query_match'); }
  }
  return { score, reasons };
}

// Stable reorder: higher score first, original engine order preserved for ties. Every input result is
// returned exactly once, so a news-mode search keeps the same recall as the same normal-mode search.
export function rankNewsResults(results, query) {
  const list = Array.isArray(results) ? results : [];
  return list
    .map((result, index) => ({ result, index, ...scoreNewsRelevance(result, query) }))
    .sort((a, b) => b.score - a.score || a.index - b.index)
    .map(item => item.result);
}

function summarizeNewsRanking(before, ranked, query) {
  const reasons = {};
  let moved = 0;
  let demoted = 0;
  let promoted = 0;
  for (let index = 0; index < before.length; index++) if (before[index] !== ranked[index]) moved++;
  for (const result of before) {
    const { score, reasons: resultReasons } = scoreNewsRelevance(result, query);
    if (score < 0) demoted++;
    else if (score > 0) promoted++;
    for (const reason of resultReasons) reasons[reason] = (reasons[reason] ?? 0) + 1;
  }
  return { applied: true, total: before.length, moved, demoted, promoted, reasons };
}

// Multi-source dedup evidence: the shared normalizer collapses duplicate URLs before ranking, so this
// records how many raw results were merged and which URLs arrived from more than one engine. The
// engines are preserved here instead of being silently dropped with the merged duplicate.
export function summarizeSourceEvidence(rawResults) {
  const groups = new Map();
  let total = 0;
  for (const item of Array.isArray(rawResults) ? rawResults : []) {
    const url = typeof item?.url === 'string' ? item.url : '';
    if (!url) continue;
    total++;
    const key = normalizeUrlForDedup(url);
    if (!groups.has(key)) groups.set(key, { url: key, engines: new Set() });
    if (item.engine) groups.get(key).engines.add(item.engine);
  }
  const multi = [...groups.values()].filter(group => group.engines.size > 1);
  return {
    raw_results: total,
    unique_urls: groups.size,
    merged: total - groups.size,
    multi_source: multi.length,
    sources: multi.map(group => ({ url: group.url, engines: [...group.engines].sort() })),
  };
}

async function readSearchJson(response, expectedProtection) {
  if (!response.body?.getReader) {
    if (expectedProtection && typeof response.arrayBuffer === 'function') {
      return parseProtectionJson(Buffer.from(await response.arrayBuffer()));
    }
    return response.json();
  }
  const reader = response.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > 2 * 1024 * 1024) throw searchError('SearXNG response exceeds the search limit', 'search_backend_size');
      chunks.push(Buffer.from(value));
    }
    const bytes = Buffer.concat(chunks);
    return expectedProtection ? parseProtectionJson(bytes) : JSON.parse(bytes.toString('utf8'));
  } finally {
    await reader.cancel().catch(() => {});
  }
}

async function requestSearch({ baseUrl, input, fetchImpl, signal, deadlineSignal, deadlineAt, cancelRecall, relaxed, expectedProtection, release, observeNative }) {
  const params = buildSearchParams(input, { relaxed });
  return new Promise((resolve, reject) => {
    const abort = () => reject(signal.aborted ? signal.reason : searchError('Search deadline exceeded', 'timeout'));
    if (deadlineSignal.aborted || performance.now() >= deadlineAt) { abort(); return; }
    deadlineSignal.addEventListener('abort', abort, { once: true });
    Promise.resolve().then(async () => {
      if (deadlineSignal.aborted || performance.now() >= deadlineAt) { abort(); return; }
      // Legacy retains exact caller signal identity. Opt-in policy/provider routing
      // also cancels transport I/O at the shared deadline without mutating the caller.
      const response = await fetchImpl(`${baseUrl.replace(/\/+$/, '')}/search?${params}`, {
        signal: cancelRecall ? deadlineSignal : signal,
        ...(release ? { redirect: 'error' } : {}),
      });
      let body;
      try { body = await readSearchJson(response, expectedProtection); }
      catch (error) {
        if (expectedProtection) throw protectionRefusal();
        if (response.ok) throw error;
      }
      if (deadlineSignal.aborted || performance.now() >= deadlineAt) { abort(); return; }
      const protection = parseSearchProtection(body, expectedProtection);
      // Even a failed HTTP response can carry a validated per-engine timeout.
      if (protection && (response.ok || protection.status !== 'complete')) observeNative(protection);
      if (protection && ['refused', 'unfinished'].includes(protection.status)) {
        throw protectionRefusal(protectionReason(protection), protection);
      }
      if (!response.ok) {
        if (protection?.status === 'partial') throw protectionRefusal(protectionReason(protection), protection);
        throw searchError(`SearXNG returned ${response.status}`, 'search_backend_status', { httpStatus: response.status });
      }
      return { body, protection };
    }).then(resolve, reject).finally(() => deadlineSignal.removeEventListener('abort', abort));
  });
}

// ---------------------------------------------------------------------------------------------
// Verified-news wiring (SPEC #78 stage C)
// ---------------------------------------------------------------------------------------------

// Fail-closed source diagnostics. A supplemental candidate source that is not wired yet (the feed
// catalog, or an unwired GDELT client) is never dropped silently and never overwritten by a later
// failure: each configured source contributes its own entry, so `hybrid` reports both without hiding
// either. `searxng` needs no entry — it is the recall path itself. A *wired* GDELT client reports its
// own real outcome instead of a blanket `gdelt_unavailable`.
function newsSourceFailures(source, { gdeltWired = false } = {}) {
  const failures = [];
  if (source === 'feeds' || source === 'hybrid') failures.push({ source: 'feeds', code: 'catalog_empty', retryable: false });
  if (!gdeltWired && (source === 'gdelt' || source === 'hybrid')) failures.push({ source: 'gdelt', code: 'gdelt_unavailable', retryable: false });
  return failures;
}

// Only a candidate source that actually produced candidates may be page-verified. `feeds` has no
// wired catalog yet, so reading the SearXNG recall as though it were a feed candidate would misreport
// recall provenance. `gdelt` reads its own discovered candidates only when a discovery client is
// wired; `searxng`/`hybrid` always read (hybrid is the SearXNG recall plus any GDELT candidates).
function newsReadSourceReady(source, { gdeltWired = false } = {}) {
  if (source === 'feeds') return false;
  if (source === 'gdelt') return gdeltWired;
  return true;
}

// GDELT discovery (SPEC #78 stage D). A discovered article is a *candidate* in the same shape as a
// normalized search result, so it flows through the existing page-verification loop unchanged. Its
// GDELT `seen_at` is carried only as a discovery-only `gdelt.seendate` temporal source (which
// news-verified.mjs classifies as non-eligible) and there is no publication claim: `published_at` /
// `published_on` stay null, so GDELT time can never become `verified` evidence.
function gdeltCandidateResult(candidate, retrievedAt) {
  let host = '';
  try { host = new URL(candidate.url).hostname.toLowerCase(); } catch { /* validated below */ }
  return {
    title: candidate.title ?? candidate.domain ?? null,
    url: candidate.url,
    content: '',
    engine: null,
    category: null,
    published_at: null,
    published_on: null,
    precision: null,
    retrieved_at: retrievedAt,
    source: { url: candidate.url, host, search_engine: null },
    temporal_evidence: [
      ...(candidate.seen_at ? [{ kind: 'seen_at', value: candidate.seen_at, on: candidate.seen_on, precision: 'instant', source: 'gdelt.seendate' }] : []),
      { kind: 'retrieved_at', value: retrievedAt, source: 'gateway.clock' },
    ],
  };
}

// Runs the injected discovery client exactly once. It never throws: an external failure becomes a
// single, separate `source_failure` (never a read failure, never a fabricated candidate).
async function collectGdeltCandidates({ discoverGdelt, query, window, signal, retrievedAt }) {
  let discovered;
  try {
    discovered = await discoverGdelt({ query, window, signal });
  } catch {
    return { candidates: [], source_failure: { source: 'gdelt', code: 'gdelt_unavailable', retryable: false } };
  }
  const failure = discovered?.source_failure;
  const source_failure = failure
    ? { source: 'gdelt', code: safeErrorToken(failure.code) ?? 'gdelt_unavailable', retryable: Boolean(failure.retryable) }
    : null;
  const candidates = (Array.isArray(discovered?.candidates) ? discovered.candidates : [])
    .filter(candidate => typeof candidate?.url === 'string' && /^https?:\/\//i.test(candidate.url))
    .map(candidate => gdeltCandidateResult(candidate, retrievedAt));
  return { candidates, source_failure };
}

// Appends discovered GDELT candidates after the primary list, dropping any URL the primary list (or an
// earlier GDELT entry) already covers under the shared dedup normalizer. The primary list keeps
// priority, so the read budget is spent on the recalled set before the supplemental candidates.
function mergeGdeltCandidates(primary, extra) {
  const seen = new Set(primary.map(item => normalizeUrlForDedup(item.url)));
  const merged = [...primary];
  for (const item of extra) {
    const key = normalizeUrlForDedup(item.url);
    if (!key || seen.has(key)) continue;
    seen.add(key);
    merged.push(item);
  }
  return merged;
}

const SAFE_ERROR_TOKEN = /^[a-z0-9_]{1,40}$/i;

// A read failure must stay diagnosable without echoing an upstream message (page body, URL, token)
// into the response, so only a short, token-shaped `kind`/`code` is kept.
function safeErrorToken(value) {
  const text = typeof value === 'string' ? value.trim() : '';
  return SAFE_ERROR_TOKEN.test(text) ? text.toLowerCase() : null;
}

function classifyReadFailure(error) {
  return { error_kind: safeErrorToken(error?.kind) ?? 'read_error', error_code: safeErrorToken(error?.code) ?? null };
}

// The evidence record for a candidate whose page read was attempted and failed. It is deliberately
// NOT `unread`: the budget did reach the page, so reporting it as never-read would hide a real
// failure. Everything non-recoverable is null — there is no publisher evidence to claim.
function readFailureEvidence(candidate, checkedAt, failure) {
  return {
    status: 'read_failure',
    source_kind: 'none',
    source: null,
    verified_eligible: false,
    published_at: null,
    published_on: null,
    precision: null,
    evidence_url: candidate?.url ?? null,
    checked_at: checkedAt,
    conflict_count: 0,
    failure,
  };
}

export async function searchSearxng({ baseUrl, input, fetchImpl = globalThis.fetch, signal, qualityFilter, timeWindowStrict, newsMode, engineHealth = defaultEngineHealth, enginePools, now = Date.now, verifyPage, discoverGdelt, evidencePolicy = 'spec78_legacy', localIndex, providerRouting, protectionState, releaseId, searchTimeoutMs = 30000 } = {}) {
  if (!Number.isInteger(searchTimeoutMs) || searchTimeoutMs < 1 || searchTimeoutMs > 30000) throw new TypeError('invalid search deadline');
  // Start once, before free recall. Routing and publisher reads inherit the remaining deadline.
  const deadlineAt = performance.now() + searchTimeoutMs;
  const deadline = AbortSignal.timeout(searchTimeoutMs);
  const deadlineSignal = signal ? AbortSignal.any([signal, deadline]) : deadline;
  signal ??= deadline;
  let expectedProtection;
  const release = releaseId !== undefined;
  // An explicitly local route has no outbound transaction, even on failure.
  // Release requests always need the protected backend and its receipt.
  const images = isImageCategory(input.categories);
  if (images && (!/^images?$/i.test(input.categories.trim()) || (input.news_mode && input.news_mode !== 'off') || input.wechat_intent !== undefined)) {
    throw searchError('images require a standalone image request', 'search_engine_not_allowed',
      { retryable: false, ...(release ? { unsentReleaseId: releaseId } : {}) });
  }
  if (!images && !release && localIndex && evidencePolicy === 'spec82_page_only' && localDayRequest(input)) {
    return localIndex({ input, now, signal: deadlineSignal });
  }
  const refuseBeforeSearch = reason => {
    const error = protectionRefusal(reason);
    if (release) error.unsentReleaseId = releaseId;
    return error;
  };
  if (release && input.wechat_intent !== undefined) throw refuseBeforeSearch('provenance_error');
  if (release && !protectionState) throw refuseBeforeSearch('manifest_required');
  if (protectionState) {
    let snapshot;
    try { snapshot = await protectionState.snapshot({ signal: deadlineSignal }); }
    catch (error) {
      throw refuseBeforeSearch(error?.reason === 'timeout' ? 'deadline_exceeded'
        : error instanceof Error && error.name === 'ProtectionError' ? error.reason : 'provenance_error');
    }
    if (snapshot?.enabled !== true || !snapshot.descriptor) throw refuseBeforeSearch();
    expectedProtection = snapshot.descriptor;
  }
  const cancelRecall = release || evidencePolicy === 'spec82_page_only' || Boolean(providerRouting?.active);
  const stages_ms = {};
  // Engine-supply governance (SPEC #74): pick the layer, validate a strict pool, and never ask an
  // engine that is inside its local cooldown. With no pool configured for the layer this is a no-op
  // and the outgoing query stays byte-for-byte the caller's own request.
  const config = enginePools == null ? enginePoolConfig() : null;
  const pools = enginePools ?? (input.engines ? config.pools
    : { ...config.pools, images: config.defaultImages, general: config.defaultGeneral });
  // News replay also accepts a fixed ISO reference time. Keep it separate from
  // the process cooldown clock unless the caller supplied a clock function.
  const healthNow = typeof now === 'function' ? now : Date.now;
  const reviewed = process.env.WAG_SEARCH_REVIEWED_ONLY === '1';
  const layer = selectEngineLayer(input);
  const allowed = pools[layer] ?? [];
  if ((images || reviewed) && !allowed.length) {
    throw searchError(images ? 'no image engines configured' : 'no reviewed engines configured', 'search_engine_pool_empty',
      { retryable: false, ...(release ? { unsentReleaseId: releaseId } : {}) });
  }
  if ((reviewed || images) && input.engines) {
    const canonical = new Map(allowed.map(engine => [engine.toLowerCase(), engine]));
    const requested = [...new Set(input.engines.split(',').map(name => name.trim().toLowerCase()))];
    if (!requested.length || requested.some(name => !canonical.has(name))) {
      throw searchError('engine outside reviewed supply', 'search_engine_not_allowed',
        { retryable: false, ...(release ? { unsentReleaseId: releaseId } : {}) });
    }
    input = { ...input, engines: requested.map(name => canonical.get(name)).join(',') };
  }
  let poolSelection = (images || reviewed) && input.engines
    ? applyEnginePool({ layer, pools: { [layer]: input.engines.split(',') }, health: engineHealth, now: healthNow })
    : input.engines ? null
    : applyEnginePool({ layer, pools, health: engineHealth, now: healthNow });
  if (poolSelection && poolSelection.engines.length === 0) {
    const error = searchError('configured engine pool has no available engines', 'search_engine_pool_empty', {
      retryable: false,
      engine_pool: poolSelection,
    });
    // This typed refusal is raised before release ingress consumption and before any backend work.
    if (release) error.unsentReleaseId = releaseId;
    throw error;
  }
  const effectiveInput = poolSelection
    ? { ...input, engines: poolSelection.engines.join(',') }
    : input;
  async function runAttempt(requestInput, relaxed, expected) {
    const attempt = engineHealth.beginAttempt(poolSelection?.engines);
    try {
      if (release) {
        try {
          await protectionState.consumeReleaseIngress(releaseId, { signal: deadlineSignal });
        } catch (error) {
          throw refuseBeforeSearch(error?.reason === 'timeout' ? 'deadline_exceeded' : error?.reason);
        }
      }
      const started = Date.now();
      const response = await requestSearch({
        baseUrl, input: requestInput, fetchImpl, signal, deadlineSignal, deadlineAt, cancelRecall,
        relaxed, expectedProtection: expected, release,
        observeNative: summary => {
          // Check the actual attempt before attributing failures or using results.
          if (inconsistentEnginePool({ engine_pool: poolSelection, outbound_protection: summary })) {
            throw protectionRefusal('provenance_error', summary);
          }
          attempt.observe(null, healthNow(), summary);
        },
      });
      stages_ms[relaxed ? 'search_retry_ms' : 'search_ms'] = Date.now() - started;
      if (reviewed && !images && Array.isArray(response.body.results)) {
        if (response.protection) checkProducers(response.body.results, response.protection, false);
        else if (response.body.results.some(row => !poolSelection.engines.includes(row?.engine))) {
          throw protectionRefusal('provenance_error', response.protection);
        }
      }
      if (!response.protection) attempt.observe(response.body, healthNow());
      return response;
    } finally {
      attempt.release();
    }
  }
  const initial = await runAttempt(effectiveInput, false, expectedProtection);

  const strictWindow = Boolean(timeWindowStrict);
  const requestedTimeRange = input.time_range ?? null;
  let { body, protection } = initial;
  let attempts = 1;
  const emptyFirst = !Array.isArray(body.results) || body.results.length === 0;
  // Strict opt-in: when a caller pins a time window and asks for strict handling, an empty first
  // response is a real answer about that window — the filter is never silently dropped to retry.
  // A protected search with no time filter would repeat the same outbound request.
  const mayRelax = !images && !release && (requestedTimeRange ? !strictWindow : !protection);
  // Legacy replies can report an engine challenge inside an HTTP 200. Never
  // hide that signal behind an empty-result retry or a provider fallback.
  function stopLegacyRecall() {
    if (protection) return false;
    const classes = failureClasses(body.unresponsive_engines);
    return Boolean(classes.captcha || classes.forbidden || classes.rate_limited);
  }
  const retryEmpty = emptyFirst && mayRelax && protection?.status !== 'partial' && !stopLegacyRecall();
  // Recheck only the original engines. Relaxing time must never broaden the pool.
  const retryEngines = retryEmpty && poolSelection
    ? poolSelection.engines.filter(engine => !engineHealth.shouldSkip(engine, healthNow()))
    : null;
  if (retryEmpty && retryEngines?.length !== 0) {
    if (retryEngines) {
      const skipped = poolSelection.engines.filter(engine => !retryEngines.includes(engine));
      poolSelection = { ...poolSelection, engines: retryEngines, cooling: [...poolSelection.cooling, ...skipped] };
    }
    const retryInput = { ...effectiveInput, ...(retryEngines ? { engines: retryEngines.join(',') } : {}), time_range: undefined };
    ({ body, protection } = await runAttempt(retryInput, true, expectedProtection ?? protection ?? undefined));
    attempts = 2;
  }

  signal = deadlineSignal;
  const retrievedAt = new Date().toISOString();
  const selected = new Set(poolSelection?.engines.map(name => name.toLowerCase()));
  const candidates = images ? (Array.isArray(body.results) ? body.results : []).filter(item =>
    selected.has(String(item?.engine).toLowerCase()) && (!item.category || isImageCategory(item.category))) : body.results;
  if (images && protection) checkProducers(candidates, protection, true);
  const { results: normalized, ...counts } = normalizeSearchBatch(candidates, retrievedAt, 20, { images });
  const filterEnabled = qualityFilter === undefined ? qualityFilterDefault() : Boolean(qualityFilter);
  const { results: filteredResults, filtered } = filterLowQualityResults(normalized, { enabled: filterEnabled });
  const partial = protection?.status === 'partial';
  const stopped = stopLegacyRecall() || Boolean(protection?.engines.some(entry =>
    ['captcha', 'access_denied', 'rate_limited', 'challenge_unknown'].includes(entry.outcome)
    || ['engine_rate', 'domestic_rate', 'lock_busy', 'operator_hold', 'cooldown'].includes(entry.reason)));
  const candidateOnly = partial || stopped;
  if (partial && filteredResults.length === 0) throw protectionRefusal(protectionReason(protection), protection);

  // Temporal honesty: when the caller pinned a time window we must say whether the results can be
  // proven to fall inside it, including when the relaxed retry silently dropped the filter. Strict
  // mode additionally refuses to count unknown / URL-inferred / timezone-less evidence as fresh.
  let results = filteredResults;
  let temporalFields = {};
  const timeRange = input.time_range ?? null;
  if (timeRange) {
    const classify = strictWindow ? strictTimeRangeCompliance : timeRangeCompliance;
    results = filteredResults.map(result => ({ ...result, time_range_status: classify(result, timeRange, retrievedAt) }));
    const applied = attempts === 1;
    const outside = results.filter(result => result.time_range_status === 'outside').length;
    const unverified = results.filter(result => result.time_range_status === 'unverified').length;
    const enforced = applied && results.length > 0 && outside === 0 && unverified === 0;
    temporalFields = {
      time_range: timeRange,
      time_range_applied: applied,
      time_range_enforced: enforced,
      time_range_note: !applied
        ? `Requested time_range '${timeRange}', but the empty-result retry dropped it; returned results are not proven within the window.`
        : results.length === 0
          ? strictWindow
            ? `Requested strict time_range '${timeRange}'; no results were returned and the filter was not relaxed.`
            : `Requested time_range '${timeRange}'; no results were returned.`
          : outside > 0 || unverified > 0
            ? `Requested time_range '${timeRange}'; ${outside} result(s) fall outside the window${unverified > 0 ? ` and ${unverified} are not proven within it` : ''}.`
            : null,
    };
  }
  if (strictWindow) temporalFields.time_window_strict = true;

  // Opt-in news mode: an explicit `newsMode` option wins; otherwise a caller that already requested
  // the SearXNG `news` category opts in. `ranked` only reorders the already-filtered, already-deduped
  // set, so its recall is unchanged; `verified` additionally reads a bounded prefix of that set and
  // returns only the publisher-proven candidates. Normal-mode output stays byte-for-byte compatible.
  const requestedNewsMode = newsMode === undefined
    ? (input.news_mode ?? (isNewsCategory(input.categories) ? 'ranked' : 'off'))
    : newsMode;
  const normalizedNewsMode = images ? 'off' : normalizeNewsMode(requestedNewsMode);
  const verifiedParams = normalizedNewsMode === 'verified' ? normalizeVerifiedParams(input) : null;
  const pageOnly = !images && evidencePolicy === 'spec82_page_only';
  const strictPageEvidence = pageOnly && (strictWindow || verifiedParams !== null);
  const newsEnabled = normalizedNewsMode !== 'off';
  const ranked = newsEnabled ? rankNewsResults(results, input.query) : null;
  const rankReferences = filterEnabled && !newsEnabled && layer === 'general' && !strictWindow &&
    selected.has('grokipedia') && /^\p{Script=Han}{2,}$/u.test(input.query.trim()) &&
    (selected.size === 1 || results.some(row => row.engine === 'grokipedia'));
  const checkFynd = filterEnabled && !newsEnabled && layer === 'general' && results.some(row => row.engine === 'fynd');
  const reviewedResults = checkFynd ? filterFyndTitles(results, input.query.trim(), filtered) : results;
  const fyndFiltered = reviewedResults.length !== results.length;
  let verifiedResults = rankReferences ? rankHanReferences(reviewedResults, input.query.trim(), filtered) : ranked ?? reviewedResults;
  let newsVerification = null;
  if (verifiedParams && !pageOnly) {
    const verifiedNow = typeof now === 'function' ? now() : now;
    const window = resolveNewsWindow({ window: verifiedParams.news_window, now: verifiedNow });
    const checkedAt = new Date(verifiedNow).toISOString();
    const gdeltWired = !candidateOnly && typeof discoverGdelt === 'function';
    const sourceFailures = newsSourceFailures(verifiedParams.news_source, { gdeltWired });
    // `news_render=auto` asks for the crawler (Crawl4AI) render path. Stage C has no wired auto read
    // path, and answering from a lightweight fetch while echoing `auto` would misreport how the page
    // was actually read, so the request fails closed: nothing is read and the reason is carried as a
    // source failure instead of a silently downgraded render.
    const renderUnsupported = verifiedParams.news_render === 'auto';
    if (renderUnsupported) sourceFailures.push({ source: 'render', code: 'render_auto_unsupported', retryable: false });
    const verifyAvailable = !stopped && typeof verifyPage === 'function';
    if (!verifyAvailable) sourceFailures.push({ source: 'read', code: 'verify_unavailable', retryable: false });

    // Candidate recall. `searxng` reads the ranked recall set; `gdelt`/`hybrid` additionally run a
    // fixed-origin GDELT discovery that only proposes candidate URLs (never verified results). The
    // discovered candidates are appended after the recall set so the read budget is spent on proven
    // recall first; a GDELT outage is recorded as one separate `source_failure`. An unwired GDELT
    // client keeps the stage-C fail-closed posture (`gdelt_unavailable`, zero reads).
    const wantsGdelt = verifiedParams.news_source === 'gdelt' || verifiedParams.news_source === 'hybrid';
    let candidates = verifiedResults;
    if (!release && wantsGdelt && gdeltWired) {
      const discovered = await collectGdeltCandidates({ discoverGdelt, query: input.query, window, signal, retrievedAt: checkedAt });
      if (discovered.source_failure) sourceFailures.push(discovered.source_failure);
      candidates = verifiedParams.news_source === 'gdelt'
        ? mergeGdeltCandidates([], discovered.candidates)
        : mergeGdeltCandidates(verifiedResults, discovered.candidates);
    } else if (wantsGdelt && verifiedParams.news_source === 'gdelt') {
      // No discovery client: keep the recall set on the books as unread candidates (fail-closed),
      // mirroring `feeds` — the SearXNG recall is never dressed up as GDELT candidates.
      candidates = verifiedResults;
    }
    const readBudget = renderUnsupported || !verifyAvailable || !newsReadSourceReady(verifiedParams.news_source, { gdeltWired })
      ? 0
      : Math.min(verifiedParams.news_max_reads, candidates.length);
    const evaluatedResults = [];
    const readFailures = [];
    for (const candidate of candidates.slice(0, readBudget)) {
      let evidence;
      try {
        const pageEvidence = await verifyPage(candidate, { signal, render: verifiedParams.news_render });
        evidence = evaluateResultEvidence(aggregatePublisherEvidence(pageEvidence, { url: candidate.url }), window, { checked_at: checkedAt });
      } catch (error) {
        // Unread and read_failure are different facts: this page WAS read and the read failed, so it
        // is counted as a failure with a safe kind/code rather than as budget we never spent.
        const failure = classifyReadFailure(error);
        readFailures.push({ url: candidate.url ?? null, ...failure });
        evidence = readFailureEvidence(candidate, checkedAt, failure);
      }
      evaluatedResults.push({ ...candidate, news_evidence: evidence });
    }
    // SPEC #78 §5.8: `results` carries only the verified, in-window, publisher-proven candidates.
    // stale / unknown / read_failure / unread are reported as counts, never mixed into results.
    verifiedResults = evaluatedResults.filter(item => item.news_evidence.status === 'verified');
    newsVerification = {
      mode: 'verified',
      source: verifiedParams.news_source,
      window: window.window,
      window_timezone: window.window_timezone,
      evaluated_at: window.evaluated_at,
      time_range_is_discovery_hint: true,
      render: verifiedParams.news_render,
      ...evaluateVerifiedStatus(evaluatedResults, {
        min_sources: verifiedParams.news_min_sources,
        candidate_count: candidates.length,
        read_attempts: readBudget,
        unread_count: candidates.length - readBudget,
      }),
      read_failures: readFailures,
      source_failures: sourceFailures,
    };
  }

  // Supply diagnostics are additive only: `engine_pool` appears when a configured layer actually
  // shaped the query, `failure_classes` whenever the backend reported engine failures, and
  // `cooldown_engines` alongside a shaped query so the cooldown is explainable. A plain search with no
  // pool configured and no failures grows no new key.
  const enginePoolField = poolSelection
    ? {
        layer: poolSelection.layer,
        engines: poolSelection.engines,
        source: poolSelection.source,
        ...(poolSelection.rejected.length ? { rejected: poolSelection.rejected } : {}),
        ...(poolSelection.cooling.length ? { cooling: poolSelection.cooling } : {}),
      }
    : null;
  const cooldownSnapshot = enginePoolField ? engineHealth.snapshot(healthNow()) : null;

  let routeCandidates = rankReferences || fyndFiltered ? verifiedResults : ranked ?? filteredResults;
  let routeReader = stopped ? undefined : verifyPage;
  let routeSourceFailures = [];
  if (pageOnly && verifiedParams) {
    const gdeltWired = !candidateOnly && typeof discoverGdelt === 'function';
    routeSourceFailures = newsSourceFailures(verifiedParams.news_source, { gdeltWired });
    if (!newsReadSourceReady(verifiedParams.news_source, { gdeltWired })) routeReader = undefined;
    if (!release && ['gdelt', 'hybrid'].includes(verifiedParams.news_source) && gdeltWired) {
      const window = resolveNewsWindow({ window: verifiedParams.news_window, now: now() });
      const discovered = await collectGdeltCandidates({ discoverGdelt, query: input.query, window, signal, retrievedAt: window.evaluated_at });
      if (discovered.source_failure) routeSourceFailures.push(discovered.source_failure);
      // PAGE routing deduplicates before reading. Preserve both lists for RRF attribution.
      routeCandidates = [...(verifiedParams.news_source === 'gdelt' ? [] : routeCandidates),
        ...discovered.candidates.map(item => ({ ...item, provider: 'gdelt' }))];
    }
  }
  // A protected partial may verify pages from the original recall without dispatching providers.
  const routed = !images && (strictPageEvidence || !candidateOnly && (pageOnly || !release && providerRouting?.active))
    ? await ((candidateOnly || release ? null : providerRouting) ?? createProviderRouting({ now })).search({ input: verifiedParams ? { ...input, ...verifiedParams, news_mode: 'verified' } : input,
        results: pageOnly ? routeCandidates : verifiedResults,
        signal, deadlineAt, verifyPage: routeReader, sourceFailures: routeSourceFailures, evidencePolicy, strict: strictPageEvidence, candidateOnly })
    : null;
  if (candidateOnly && pageOnly && !strictPageEvidence) {
    const checkedAt = new Date(now()).toISOString();
    const window = resolveNewsWindow({ window: verifiedParams?.news_window, now: Date.parse(checkedAt) });
    verifiedResults = verifiedResults.map(item => {
      const evidence = evaluateSpec82Evidence({}, window, { auxiliary: item.temporal_evidence, checked_at: checkedAt });
      return { ...item, content: item.content.replace(/^\[WAG (?:publisher|search engine) [^\n]*\]\n/, ''),
        published_at: null, published_on: null, precision: null, ...(timeRange ? { time_range_status: 'unverified' } : {}),
        provider: 'searxng', providers: ['searxng'], cluster_representative: false,
        policy: evidencePolicy, date_level: evidence.evidence_level, state: evidence.status, spec82_evidence: evidence };
    });
    if (timeRange) {
      temporalFields.time_range_enforced = false;
      temporalFields.time_range_note = 'Partial results do not have publisher page verification.';
    }
  }
  if (routed && evidencePolicy === 'spec78_legacy' && (strictWindow || normalizedNewsMode === 'verified')) {
    // Enabling a provider must not make its API date satisfy the legacy verified contract.
    routed.results = routed.results.filter(item => verifiedResults.some(original => normalizeUrlForDedup(original.url) === normalizeUrlForDedup(item.url)));
  }
  if (routed && newsEnabled) {
    const before = routed.results;
    routed.results = rankNewsResults(before, input.query);
    routed.news_ranking = summarizeNewsRanking(before, routed.results, input.query);
  }
  if (partial && (routed?.results ?? verifiedResults).length === 0) {
    throw protectionRefusal(protectionReason(protection), protection);
  }
  // Free-only protected searches skip provider fusion. Report the same provenance
  // without scheduling publisher reads or upgrading engine dates to page proof.
  if (protection && !routed && !release && !images && !pageOnly && !verifiedParams) {
    verifiedResults = verifiedResults.map(item => {
      const evidence = evaluateSpec82Evidence({}, {}, { auxiliary: item.temporal_evidence, checked_at: retrievedAt });
      return { ...item, provider: 'searxng', providers: ['searxng'], cluster_representative: false,
        policy: evidencePolicy, date_level: evidence.evidence_level, state: evidence.status, spec82_evidence: evidence };
    });
  }
  // Record only what the responses establish. A relaxed retry can hide an earlier
  // failure, and a successful fallback must never carry a zero-result diagnosis.
  let zeroResultReason;
  if (!(routed?.results ?? verifiedResults).length) {
    const failed = [initial, { body, protection }].some(reply => !reply.protection
      && Array.isArray(reply.body.unresponsive_engines) && reply.body.unresponsive_engines.length);
    const admitted = protection?.engines.filter(entry => entry.status === 'admitted');
    if (failed) zeroResultReason = 'engine_failure_reported';
    else if (Array.isArray(body.results) && body.results.length) zeroResultReason = 'no_eligible_results';
    else if (routed?.provider_attempts?.length || routeSourceFailures.length || newsVerification?.source_failures?.length
        || routeCandidates.length || !Array.isArray(body.results) || !Array.isArray(initial.body.results)) {
      zeroResultReason = 'unknown';
    } else if (!protection) zeroResultReason = 'upstream_empty';
    else if (!admitted.length) zeroResultReason = 'no_engine_admitted';
    else zeroResultReason = admitted.every(entry => entry.outcome === 'empty' && entry.result_count === 0 && !entry.deadline_exceeded)
      ? 'confirmed_empty' : 'unknown';
  }
  return {
    results: verifiedResults,
    number_of_results: partial || images || rankReferences || fyndFiltered ? verifiedResults.length : body.number_of_results ?? results.length,
    ...(images ? { image_counts: {
      received: Array.isArray(body.results) ? body.results.length : 0,
      selected: candidates.length, ...counts, filtered: filtered.length, returned: verifiedResults.length,
    } } : {}),
    stages_ms,
    attempts,
    filtered_out: filtered.length,
    filtered_reasons: countReasons(filtered),
    ...(zeroResultReason ? { zero_result_reason: zeroResultReason } : {}),
    ...(zeroResultReason === 'confirmed_empty' && protection?.status === 'complete'
      && layer === 'news' && !release && !verifiedParams && !strictWindow && !input.time_range
      && protection.engines.length === 1 && protection.engines[0].engine === 'chinaso news'
      && /\p{Script=Han}/u.test(input.query) && Array.from(input.query.trim()).length >= 12
      ? { query_hint: 'ChinaSo News found no matches. For a separate search, use a short topic or entity name and keep essential qualifiers.' }
      : {}),
    publication_date_coverage: publicationDateCoverage(verifiedResults),
    ...temporalFields,
    ...(protection ? { outbound_protection: protection, retryable: protection.retryable } : {}),
    ...(candidateOnly ? { degraded: true, retryable: false } : {}),
    ...(candidateOnly && pageOnly ? { evidence_policy: evidencePolicy } : {}),
    ...(enginePoolField ? { engine_pool: enginePoolField } : {}),
    ...(newsEnabled
      ? {
          news_mode: true,
          news_ranking: summarizeNewsRanking(results, ranked, input.query),
          dedup: summarizeSourceEvidence(body.results),
          ...(newsVerification ? { news_verification: newsVerification } : {}),
        }
      : {}),
    ...(!protection && Object.prototype.hasOwnProperty.call(body, 'unresponsive_engines')
      ? { unresponsive_engines: body.unresponsive_engines, failure_classes: failureClasses(body.unresponsive_engines) }
      : {}),
    ...(routed ?? {}),
    // Preserve disclosure when the retry dropped the discovery filter.
    ...(temporalFields.time_range_applied === false ? temporalFields : {}),
    ...(routed ? { number_of_results: routed.results.length } : {}),
    ...(cooldownSnapshot && cooldownSnapshot.cooldown_engines.length
      ? { cooldown_engines: cooldownSnapshot.cooldown_engines }
      : {}),
  };
}
