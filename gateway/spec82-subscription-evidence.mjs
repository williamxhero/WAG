// Offline only: reuse the accepted extractor/evaluator; never fetch or persist HTML.
import { JSDOM } from 'jsdom';
import { mismatchedPageIdentity } from './spec82-page-identity.mjs';
import { extractPageEvidence, normalizePagePublicationDate, normalizeUrlForDedup, pagePublicationEvidenceLevel } from './evidence-metadata.mjs';
import { evaluateIndexedEvidence } from './spec82-evidence.mjs';
import { resolveNewsWindow } from './news-verified.mjs';

function safeUrl(value) {
  const url = new URL(value);
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.search) throw new Error();
  return normalizeUrlForDedup(url.href);
}
function rawDate(value) {
  return typeof value === 'string' && value.length <= 128 && /^[0-9A-Za-z ,:+./年年月日时分秒-]+$/.test(value)
    && /\d{4}/.test(value) && !/secret|token|password|bearer|api.?key/i.test(value) ? value : null;
}
function dateRecord(record) {
  const raw = rawDate(record.original ?? record.raw);
  const source = record.source;
  const known = typeof source === 'string' && (pagePublicationEvidenceLevel(source)
    || /^(?:html\.|feed\.item\.)[\w.[\]=" -]+$/.test(source));
  return Object.fromEntries(Object.entries({
    source: known ? source.slice(0, 160) : null,
    raw, value: record.value ?? null, on: record.on ?? null, precision: record.precision ?? null,
    evidence_level: record.evidence_level ?? null, valid_date: record.valid_date ?? null,
  }).filter(([, value]) => value !== undefined));
}

const SNAPSHOT_NOISE = 'script, style, noscript, template, nav, aside, footer, iframe, form, [hidden], [aria-hidden="true"]';

function headingText(node) {
  if (!node || node.closest(SNAPSHOT_NOISE)) return '';
  const clone = node.cloneNode(true);
  for (const child of clone.querySelectorAll(SNAPSHOT_NOISE)) child.remove();
  return clone.textContent.trim();
}

function articleTitle(document, scope, url, titleSelector) {
  if (titleSelector) {
    const selected = document.querySelector(titleSelector);
    if (!selected || selected.closest(SNAPSHOT_NOISE)) return '';
    return selected.getAttribute('content') ?? headingText(selected);
  }
  if (new URL(url).pathname === '/' && document.title.trim()) return document.title;
  return headingText(scope.querySelector('h1')) || headingText(document.querySelector('h1'))
    || document.querySelector('meta[name="ArticleTitle" i]')?.content.trim() || document.title;
}

function compactHeadline(text) {
  return text.replace(/\s+/g, ' ').trim().slice(0, 300);
}

function snapshotArticle(html, url, selector, titleSelector, clusterTitleSelector) {
  const finalUrl = safeUrl(url);
  if (mismatchedPageIdentity(html, finalUrl, safeUrl, { allowTranslatedCanonical: true })) return null;
  const dom = new JSDOM(html, { url: finalUrl });
  try {
    const document = dom.window.document;
    const scope = document.querySelector(selector);
    if (!scope) return null;
    if (scope.closest(SNAPSHOT_NOISE)) return null;
    for (const node of scope.querySelectorAll(SNAPSHOT_NOISE)) node.remove();
    const title = compactHeadline(articleTitle(document, scope, finalUrl, titleSelector));
    const clusterTitle = clusterTitleSelector
      ? compactHeadline(articleTitle(document, scope, finalUrl, clusterTitleSelector)) : '';
    const paragraphs = [...scope.querySelectorAll('p')].map(node => node.textContent);
    const body = (paragraphs.length ? paragraphs.join(' ') : scope.textContent).replace(/\s+/g, ' ').trim().slice(0, 12000);
    if (!title || !body) return null;
    return { title, body, ...(clusterTitle && clusterTitle !== title ? { cluster_title: clusterTitle } : {}) };
  } finally {
    dom.window.close();
  }
}

async function readRequest() {
  const limit = 1_100_000;
  const pageLimit = 1_048_576;
  // A single control byte can occupy six bytes in a JSON string.
  const chunks = [];
  let size = 0;
  for await (const chunk of process.stdin) {
    size += chunk.length;
    if (size > limit + 5 * pageLimit) throw new Error();
    chunks.push(chunk);
  }
  const request = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(Buffer.concat(chunks)));
  const page = request.operation === 'evaluate' || request.operation === 'snapshot_article';
  if (page) {
    if (typeof request.html !== 'string') throw new Error();
    const bytes = Buffer.byteLength(request.html);
    if (bytes > pageLimit) throw new Error();
    // Discount only the escaping added by the Python serializer to the HTML.
    if (size > limit) size -= Buffer.byteLength(JSON.stringify(request.html)) - 2 - bytes;
  }
  if (size > limit) throw new Error();
  return request;
}

try {
  const request = await readRequest();
  const window = resolveNewsWindow({ now: request.now, window: request.window });
  if (request.operation === 'window') process.stdout.write(JSON.stringify(window));
  else if (request.operation === 'publication_levels') {
    process.stdout.write(JSON.stringify(request.sources.map(source =>
      typeof source === 'string' ? pagePublicationEvidenceLevel(source) : null)));
  }
  else if (request.operation === 'local_urls') {
    process.stdout.write(JSON.stringify(request.urls.map(value => {
      try {
        const url = new URL(value);
        if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return null;
        return normalizeUrlForDedup(value);
      } catch { return null; }
    })));
  }
  else if (request.operation === 'snapshot_article') {
    if (typeof request.selector !== 'string' || !request.selector.length || request.selector.length > 160
      || [request.title_selector, request.cluster_title_selector].some(selector => selector != null
        && (typeof selector !== 'string' || !selector.length || selector.length > 160))) throw new Error();
    process.stdout.write(JSON.stringify(snapshotArticle(request.html, request.url, request.selector,
      request.title_selector, request.cluster_title_selector)));
  }
  else {
    if (request.operation !== 'evaluate' || !Number.isFinite(Date.parse(request.retrieved_at))) throw new Error();
    const finalUrl = safeUrl(request.validated_url);
    const matched = safeUrl(request.page_url) === finalUrl && !mismatchedPageIdentity(request.html, finalUrl, safeUrl);
    const page = extractPageEvidence(request.html, finalUrl, {}, request.retrieved_at, { chinesePublicationDates: true });
    if (!Array.isArray(request.feed_dates ?? []) || (request.feed_dates ?? []).length > 3) throw new Error();
    const auxiliary = (request.feed_dates ?? []).map(record => {
      if (!/^feed\.item\.(pubDate|published|updated)$/.test(record.source)) throw new Error();
      const raw = rawDate(record.raw);
      let parsed = normalizePagePublicationDate(raw);
      // RFC822 feed claims are diagnostics only, never independent page proof.
      if (!parsed && raw && /\b(?:GMT|UTC)\b/.test(raw) && Number.isFinite(Date.parse(raw))) {
        parsed = { value: new Date(raw).toISOString(), precision: 'instant' };
      }
      return { source: record.source, raw, ...parsed };
    });
    const verdict = evaluateIndexedEvidence(page, window, { auxiliary, checked_at: request.retrieved_at });
    const evidence = {
      status: matched ? verdict.status : 'unknown', reason: matched ? verdict.reason : 'mismatched_evidence_url',
      evidence_level: verdict.evidence_level, source: verdict.source,
      published_at: matched ? verdict.published_at : null, published_on: matched ? verdict.published_on : null,
      precision: verdict.precision, evidence_url: finalUrl, checked_at: request.retrieved_at,
      conflict_count: verdict.conflict_count, diagnostics: verdict.diagnostics.slice(0, 64).map(dateRecord),
      conflicts: verdict.conflicts.slice(0, 64).map(dateRecord),
    };
    process.stdout.write(JSON.stringify({ window, classification: evidence.status, evidence,
      raw_fields: (page.publication_candidates ?? []).slice(0, 64).map(dateRecord), feed_dates: auxiliary.map(dateRecord) }));
  }
} catch {
  process.stderr.write('subscription_evidence_invalid\n');
  process.exitCode = 1;
}
