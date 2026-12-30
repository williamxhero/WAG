// Offline boundary for the local SQLite query command.
import { readFileSync } from 'node:fs';
import { resolveNewsWindow } from './news-verified.mjs';
import { reprintRankFusion } from './spec82-reprint-fusion.mjs';

const { sources, window, now, strict, limit, witnesses, corpusOrder, preferredUrl, gateway,
  stages, candidateOrder, corpusRank } =
  JSON.parse(readFileSync(0, 'utf8'));
const resolved = resolveNewsWindow({ window, now });
const compactCredit = ({ source, publisher, tier, rank, score, result }) => ({
  source, publisher, tier, rank, score, document_id: result.document_id,
});
function evaluate(ranked, archive, order, fingerprints) {
  const counts = { stale_count: 0, unknown_count: 0, candidate_count: 0 };
  function countClusters(statuses) {
    counts.candidate_count = statuses.length;
    for (const status of statuses) {
      if (status === 'out_of_window') counts.stale_count++;
      else if (status !== 'verified') counts.unknown_count++;
    }
  }
  const results = reprintRankFusion(ranked, resolved, {
    strict, limit, witnesses: archive, corpusOrder: order, preferredUrl, fingerprints,
    onEvaluated: gateway ? countClusters : undefined,
  }).map(cluster => ({
    ...cluster,
    contributors: cluster.contributors.map(compactCredit),
    members: cluster.members.map(({ url, contributions, witness }) => ({
      url, witness, contributions: contributions.map(compactCredit),
    })),
  }));
  return { window: resolved, results, ...(gateway ? { counts } : {}) };
}

function search() {
  if (!stages) return evaluate(sources, witnesses, corpusOrder);
  const articles = new Map();
  for (const { results, ...metadata } of sources) {
    for (const result of results) articles.set(result.document_id, { ...metadata, result });
  }
  const fingerprints = new WeakMap();
  const ranked = new Map();
  const urls = [];
  for (const [stage, { count, mode }] of stages.entries()) {
    for (const id of candidateOrder.slice(urls.length, count)) {
      const { result, ...metadata } = articles.get(id);
      if (!ranked.has(metadata.source)) ranked.set(metadata.source, { ...metadata, results: [] });
      ranked.get(metadata.source).results.push(result);
      urls.push(result.url);
    }
    const later = candidateOrder.slice(count).map(id => articles.get(id));
    const report = evaluate([...ranked.values()], later.concat(witnesses),
      corpusRank || mode === 'field_fallback' ? urls : undefined, fingerprints);
    if (report.results.length || stage === stages.length - 1) return { ...report, stage };
  }
}
process.stdout.write(JSON.stringify(search()));
