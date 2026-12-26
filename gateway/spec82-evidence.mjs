// SPEC82 offline page-only policy. No route integration, I/O, credentials or provider calls.
// SPEC78's separate controlled-feed policy is intentionally unchanged.
import { matchingPublisherDay, normalizePagePublicationDate, normalizeUrlForDedup, pagePublicationDateText, pagePublicationEvidenceLevel } from './evidence-metadata.mjs';
import { classifyVerifiedWindow, resolveNewsWindow } from './news-verified.mjs';

function consistentProof(proof, row) {
  return proof?.status === 'verified' && proof.conflict_count === 0 && proof.reason == null
    && (!Object.hasOwn(proof, 'conflicts') || (Array.isArray(proof.conflicts) && proof.conflicts.length === 0))
    && ['published_on', 'published_at', 'precision'].every(key => proof[key] === row[key]);
}

export function verifiedPublisherPage(row) {
  const proof = row?.spec82_evidence;
  if (row?.state !== 'verified' || row.policy !== 'spec82_page_only' || !consistentProof(proof, row)
      || !['E1', 'E2'].includes(proof.evidence_level)
      || proof.evidence_level !== row.date_level || typeof proof.source !== 'string'
      || pagePublicationEvidenceLevel(proof.source) !== proof.evidence_level
      || !proof.published_on || !['day', 'instant'].includes(proof.precision)
      || (Object.hasOwn(row, 'time_range_status') && row.time_range_status !== 'within')
      || (Object.hasOwn(row, 'final_url') && row.final_url !== row.url)
      || (Object.hasOwn(row, 'source') && row.source?.url !== row.url)) return null;
  // Agreement alone cannot validate an impossible civil date or a mismatched UTC day.
  const publication = normalizePagePublicationDate(proof.precision === 'day' ? proof.published_on : proof.published_at);
  if (publication?.precision !== proof.precision || publication.on !== proof.published_on
      || (proof.precision === 'day' && proof.published_at != null)) return null;
  const news = row.news_evidence;
  if (Object.hasOwn(row, 'news_evidence') && (!consistentProof(news, row)
      || news.verified_eligible !== true || news.source_kind !== 'page_publisher'
      || news.source !== proof.source || news.evidence_url !== proof.evidence_url)) return null;
  if (row.provider === 'local_index' || row.engine === 'local_index' || row.source?.search_engine === 'local_index') {
    if (row.provider !== 'local_index' || row.engine !== 'local_index' || row.source?.search_engine !== 'local_index'
        || proof.checked_at !== row.retrieved_at || (news && news.checked_at !== row.retrieved_at)
        || captureFailure(proof, row.retrieved_at)) return null;
  }
  try {
    const url = new URL(proof.evidence_url);
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return null;
    if (row.url === proof.evidence_url || (row.provider === 'local_index' && row.engine === 'local_index'
        && row.source?.search_engine === 'local_index' && normalizeUrlForDedup(url.href) === row.url)) return url;
  } catch { /* Invalid publisher evidence does not interrupt a search. */ }
  return null;
}

// The gateway audit already supplies the trace ID. Never copy query text,
// page paths, titles or unverified discovery hosts into the monthly rollup.
export function verifiedHostAudit(search, now = Date.now()) {
  if (search?.release_id || search?.evidence_policy !== 'spec82_page_only' || !Array.isArray(search.results)) return {};
  const hosts = new Set();
  for (const row of search.results) {
    const url = verifiedPublisherPage(row);
    if (!url) continue;
    const host = url.hostname.replace(/\.$/, '');
    if (host.length <= 253 && /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$/.test(host)
        && !/\.(?:local|internal|localhost|invalid|test|example|onion)$/.test(host)) hosts.add(host);
  }
  return { verified_sources: { month: new Date(now).toISOString().slice(0, 7), hosts: [...hosts].sort() } };
}

// Replaying a stored page cannot attest to a release that had not happened
// when it was captured. Historical queries may predate the capture itself.
export function evaluateIndexedEvidence(page, window, options) {
  const evidence = evaluateSpec82Evidence(page, window, options);
  if (!['verified', 'out_of_window'].includes(evidence.status)) return evidence;
  const reason = captureFailure(evidence, page.retrieved_at);
  return reason ? { ...evidence, status: 'unknown', reason } : evidence;
}

function captureFailure(evidence, retrievedAt) {
  const observed = normalizePagePublicationDate(retrievedAt);
  if (observed?.precision !== 'instant') return 'invalid_snapshot_time';
  const afterCapture = evidence.precision === 'instant'
    ? Date.parse(evidence.published_at) > Date.parse(observed.value)
    : evidence.published_on > resolveNewsWindow({ now: observed.value, window: 'calendar_today' }).window_date;
  return afterCapture ? 'publication_after_capture' : null;
}

function evidenceLevel(record, allowPage) {
  const page = allowPage && record.kind === 'published_at' ? pagePublicationEvidenceLevel(record.source) : null;
  if (page) return page;
  if (/^(?:url\.|sitemap\.)/i.test(record.source ?? '')) return 'E3';
  if (/^(?:feed\.|searxng\.|api\.|provider\.|gdelt)/i.test(record.source ?? '')) return 'E4';
  return 'E5';
}

export function evaluateSpec82Evidence(pageEvidence = {}, window = {}, { auxiliary = [], checked_at = null } = {}) {
  const temporal = Array.isArray(pageEvidence.temporal_evidence) ? pageEvidence.temporal_evidence : [];
  const declarations = Array.isArray(pageEvidence.publication_candidates) ? pageEvidence.publication_candidates : temporal;
  const pageRecords = [...declarations, ...(declarations === temporal ? [] : temporal.filter(record => record.kind !== 'published_at'))];
  const records = [...pageRecords, ...auxiliary];
  const diagnostics = records.map((record, index) => {
    const parsed = normalizePagePublicationDate(record.raw ?? record.value ?? record.on);
    const valid = parsed && (parsed.precision === record.precision || (record.precision === 'unknown-timezone' && parsed.precision === 'day' && !record.value));
    return { ...record, evidence_level: evidenceLevel(record, index < pageRecords.length), valid_date: Boolean(valid), ...(valid ? { value: parsed.value, on: parsed.on } : {}) };
  });
  const pageProofs = diagnostics.filter(record => ['E1', 'E2'].includes(record.evidence_level) && record.valid_date);
  const page = pageProofs[0];
  const matchingInstant = pageProofs.find(record => matchingPublisherDay(page, record));
  const claim = diagnostics.find(record => record.evidence_level === 'E4' && (record.value || record.on));
  const conflicts = [...(Array.isArray(pageEvidence.conflicts) ? pageEvidence.conflicts : [])];
  if (page) {
    for (const record of diagnostics.filter(record => ['E1', 'E2', 'E3'].includes(record.evidence_level))) {
      const pageRecord = record.evidence_level !== 'E3';
      const anchor = pageRecord ? matchingInstant ?? page : page;
      let same = anchor.on && record.on ? anchor.on === record.on : true;
      if (anchor.value && record.value) {
        same = anchor.value === record.value;
      } else if (pageRecord && anchor.precision === 'instant' && record.precision === 'day') {
        same = record.valid_date && matchingPublisherDay(record, anchor);
      } else if (matchingInstant && pageRecord && record.precision === 'unknown-timezone') {
        same = false;
      } else if (anchor.precision === 'unknown-timezone' && record.precision === 'unknown-timezone') {
        same = pagePublicationDateText(anchor.raw) === pagePublicationDateText(record.raw);
      }
      if (!same && !conflicts.some(conflict => conflict.source === record.source && conflict.value === record.value && conflict.on === record.on && conflict.raw === record.raw)) conflicts.push(record);
    }
  }
  const conflict = conflicts.length > 0 || declarations.some(record => record.conflict);
  // Resolve the publication independently of the query window. An explicit day
  // still cannot prove a rolling-window instant. Keep the unzoned time in diagnostics.
  const matchingDay = !conflict && page?.precision === 'unknown-timezone'
    ? pageProofs.find(record => record.precision === 'day' && record.on === page.on)
    : null;
  const publication = conflict ? page : matchingInstant ?? matchingDay ?? page;
  const verdict = publication && !conflict ? classifyVerifiedWindow({ ...publication, source_kind: 'page_publisher' }, window) : 'unknown';
  return {
    status: page ? (verdict === 'stale' ? 'out_of_window' : verdict) : claim ? 'claimed' : 'unknown',
    evidence_level: publication?.evidence_level ?? claim?.evidence_level ?? (diagnostics.some(record => record.evidence_level === 'E3') ? 'E3' : 'E5'),
    source: publication?.source ?? claim?.source ?? null,
    published_at: publication?.value ?? null,
    published_on: publication?.on ?? null,
    precision: publication?.precision ?? null,
    evidence_url: pageEvidence.source?.url ?? null,
    checked_at,
    reason: conflict ? 'conflicting_evidence' : null,
    diagnostics,
    conflicts,
    conflict_count: conflicts.length,
  };
}
