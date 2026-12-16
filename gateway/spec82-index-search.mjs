// Offline boundary for the local SQLite query command.
import { readFileSync } from 'node:fs';
import { resolveNewsWindow } from './news-verified.mjs';
import { reprintRankFusion } from './spec82-reprint-fusion.mjs';

const { sources, window, now, strict, limit, witnesses, corpusOrder, preferredUrl } =
  JSON.parse(readFileSync(0, 'utf8'));
const resolved = resolveNewsWindow({ window, now });
const compactCredit = ({ source, publisher, tier, rank, score, result }) => ({
  source, publisher, tier, rank, score, document_id: result.document_id,
});
const results = reprintRankFusion(sources, resolved, { strict, limit, witnesses, corpusOrder, preferredUrl }).map(cluster => ({
  ...cluster,
  contributors: cluster.contributors.map(compactCredit),
  members: cluster.members.map(({ url, contributions, witness }) => ({
    url, witness, contributions: contributions.map(compactCredit),
  })),
}));
process.stdout.write(JSON.stringify({ window: resolved, results }));
