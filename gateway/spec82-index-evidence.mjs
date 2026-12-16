// Offline bridge only: reuse merged SPEC82 extraction and window policy, never fetch a URL.
import { readFileSync } from 'node:fs';
import { extractPageEvidence, normalizeUrlForDedup } from './evidence-metadata.mjs';
import { evaluateIndexedEvidence } from './spec82-evidence.mjs';
import { resolveNewsWindow } from './news-verified.mjs';
import { mismatchedPageIdentity } from './spec82-page-identity.mjs';

const request = JSON.parse(readFileSync(0, 'utf8'));
const window = resolveNewsWindow({ now: request.now, window: request.window ?? 'rolling_24h' });
function validUrl(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password;
  } catch { return false; }
}

// Discovery only. Keep these fields out of article text, cluster matching and
// date evidence. No linked image or navigation target is fetched.
function portalHints(document, url) {
  if (!document.head || url.search || !/^\/(?:[^/]+\/)?$/.test(url.pathname)) return null;
  const labels = new Set();
  const targets = new Set([normalizeUrlForDedup(url.href)]);
  for (const image of document.querySelectorAll('a[href] img[aria-label], a[href] img[alt]')) {
    if (image.closest('header, form, noscript, [inert], [role="navigation"]')) continue;
    const label = (image.getAttribute('aria-label')?.trim() || image.getAttribute('alt')?.trim() || '').replace(/\s+/g, ' ');
    if (label.length < 2 || label.length > 80 || !/(?:库|汇编|目录)$/.test(label)) continue;
    let hidden = false;
    for (let node = image; node; node = node.parentElement) {
      if (node.style?.display === 'none' || node.style?.visibility === 'hidden') {
        hidden = true;
        break;
      }
    }
    if (hidden) continue;
    const link = image.closest('a[href]');
    let target;
    try { target = new URL(link.href); } catch { continue; }
    if (target.protocol !== url.protocol || target.username || target.password || target.port !== url.port ||
        (target.hostname !== url.hostname && !target.hostname.endsWith('.' + url.hostname))) continue;
    const key = normalizeUrlForDedup(target.href);
    if (targets.has(key) || labels.has(label)) continue;
    targets.add(key);
    labels.add(label);
    if (labels.size === 32) break;
  }
  const descriptions = document.head.querySelectorAll('meta[name="description" i][content]');
  const description = url.pathname === '/' && descriptions.length === 1
    ? descriptions[0].content.replace(/\s+/g, ' ').trim().slice(0, 512) : '';
  return labels.size || description ? { labels: [...labels], description } : null;
}

function extractBoundPage(record, canonicalUrl, inspectDocument) {
  const finalUrl = record.page_url ?? record.canonical_url;
  const page = extractPageEvidence(record.html, finalUrl, {}, record.observed_at ?? request.now,
    { chinesePublicationDates: true, inspectDocument });
  try {
    page.publication_identity_validated = normalizeUrlForDedup(finalUrl) === canonicalUrl &&
      !mismatchedPageIdentity(record.html, canonicalUrl, normalizeUrlForDedup);
  } catch {
    page.publication_identity_validated = false;
  }
  return page;
}

const results = request.records.map(record => {
  if (!validUrl(record.canonical_url)) throw new TypeError('Invalid document URL');
  const canonicalUrl = normalizeUrlForDedup(record.canonical_url);
  let hints;
  const page = request.operation === 'extract'
    ? extractBoundPage(record, canonicalUrl, (document, url) => { hints = portalHints(document, url); })
    : record.page;
  const evidence = evaluateIndexedEvidence(page, window, {
    auxiliary: record.auxiliary ?? [], checked_at: page.retrieved_at,
  });
  const pageCanonical = page.source?.canonical_url;
  if (page.publication_identity_validated === false ||
      !validUrl(evidence.evidence_url) || normalizeUrlForDedup(evidence.evidence_url) !== canonicalUrl ||
      (pageCanonical && normalizeUrlForDedup(pageCanonical) !== canonicalUrl)) {
    evidence.status = 'unknown';
    evidence.reason = 'mismatched_evidence_url';
  }
  const retentionEvidence = evaluateIndexedEvidence(page, resolveNewsWindow({ now: request.now, window: 'calendar_today' }), {
    auxiliary: record.auxiliary ?? [], checked_at: page.retrieved_at,
  });
  const usable = !evidence.reason && ['E1', 'E2'].includes(retentionEvidence.evidence_level)
    && ['verified', 'out_of_window'].includes(retentionEvidence.status);
  const publication = usable ? retentionEvidence.published_at
    ?? (retentionEvidence.precision === 'day' ? `${retentionEvidence.published_on}T00:00:00+08:00` : null) : null;
  return { page, evidence, canonical_url: canonicalUrl, publication,
    ...(hints && evidence.reason !== 'mismatched_evidence_url' ? { portal_hints: hints } : {}) };
});
process.stdout.write(JSON.stringify(results));
