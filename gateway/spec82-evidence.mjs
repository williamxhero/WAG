// SPEC82 offline page-only policy. No route integration, I/O, credentials or provider calls.
// SPEC78's separate controlled-feed policy is intentionally unchanged.
import { matchingPublisherDay, normalizePagePublicationDate, pagePublicationDateText, pagePublicationEvidenceLevel } from './evidence-metadata.mjs';
import { classifyVerifiedWindow, resolveNewsWindow } from './news-verified.mjs';

// Replaying a stored page cannot attest to a release that had not happened
// when it was captured. Historical queries may predate the capture itself.
export function evaluateIndexedEvidence(page, window, options) {
  const evidence = evaluateSpec82Evidence(page, window, options);
  if (!['verified', 'out_of_window'].includes(evidence.status)) return evidence;
  const observed = normalizePagePublicationDate(page.retrieved_at);
  if (observed?.precision !== 'instant') {
    return { ...evidence, status: 'unknown', reason: 'invalid_snapshot_time' };
  }
  const afterCapture = evidence.precision === 'instant'
    ? Date.parse(evidence.published_at) > Date.parse(observed.value)
    : evidence.published_on > resolveNewsWindow({ now: observed.value, window: 'calendar_today' }).window_date;
  return afterCapture ? { ...evidence, status: 'unknown', reason: 'publication_after_capture' } : evidence;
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
  // A labeled civil day can establish the calendar window even if a higher-ranked field
  // reports only an unzoned time on that day. Keep the time in the diagnostics.
  const matchingDay = !conflict && window.window === 'calendar_today' && page?.precision === 'unknown-timezone'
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
