// Offline boundary for the local SQLite query command.
import { readFileSync } from 'node:fs';
import { resolveNewsWindow } from './news-verified.mjs';
import { reprintRankFusion } from './spec82-reprint-fusion.mjs';

const { sources, window, now, strict, limit, witnesses, corpusOrder, preferredUrl, gateway } =
  JSON.parse(readFileSync(0, 'utf8'));
const resolved = resolveNewsWindow({ window, now });
const compactCredit = ({ source, publisher, tier, rank, score, result }) => ({
  source, publisher, tier, rank, score, document_id: result.document_id,
});
const counts = { stale_count: 0, unknown_count: 0, candidate_count: 0 };
function countClusters(statuses) {
  counts.candidate_count = statuses.length;
  for (const status of statuses) {
    if (status === 'out_of_window') counts.stale_count++;
    else if (status !== 'verified') counts.unknown_count++;
  }
}
const results = reprintRankFusion(sources, resolved, {
  strict, limit, witnesses, corpusOrder, preferredUrl, onEvaluated: gateway ? countClusters : undefined,
}).map(cluster => ({
  ...cluster,
  contributors: cluster.contributors.map(compactCredit),
  members: cluster.members.map(({ url, contributions, witness }) => ({
    url, witness, contributions: contributions.map(compactCredit),
  })),
}));
process.stdout.write(JSON.stringify({ window: resolved, results, ...(gateway ? { counts } : {}) }));
