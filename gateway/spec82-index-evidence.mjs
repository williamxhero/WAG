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

function extractBoundPage(record, canonicalUrl) {
  const finalUrl = record.page_url ?? record.canonical_url;
  const page = extractPageEvidence(record.html, finalUrl, {}, record.observed_at ?? request.now,
    { chinesePublicationDates: true });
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
  const page = request.operation === 'extract'
    ? extractBoundPage(record, canonicalUrl)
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
  return { page, evidence, canonical_url: canonicalUrl, publication };
});
process.stdout.write(JSON.stringify(results));
