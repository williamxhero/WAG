import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { summarizeProviderObservations } from '../gateway/news-quality.mjs';
import { parseProtectionJson } from '../gateway/outbound-protection.mjs';

// Offline replay only. The first report predates the required started_at field.
export const sources = [
  'docs/spec138-provider-live-observations-20261228.json',
  'docs/spec138-provider-live-followup-20261229.json',
  'docs/spec138-provider-e4-live-20261229.json',
  'docs/spec138-provider-observation-refusal-20261229.json',
];
const schemas = ['wag.spec138.provider-live-observations.v1', 'wag.spec138.provider-live-followup.v1',
  'wag.spec138.provider-e4-live.v1', 'wag.provider-observation.v1'];

export function replay(files) {
  if (files.length < 2 || files.length > sources.length) throw new Error('Invalid archive length');
  const rows = [];
  const excluded_ids = [];
  const source_reports = files.map((bytes, i) => {
    const data = parseProtectionJson(bytes);
    const sha256 = createHash('sha256').update(bytes.toString('utf8').replaceAll('\r\n', '\n')).digest('hex');
    if (data.schema !== schemas[i]) throw new Error('Invalid archive schema');
    const batch = i === 3 ? [data] : data.observations;
    if (!Array.isArray(batch) || !batch.length) throw new Error('Invalid archive observations');
    if (i === 0) {
      // Only this exact LF-normalized Git blob permits the three legacy exclusions.
      if (sha256 !== 'dca992193989be7fa16013df85778f2c6ec4d0a1771f5a015cbd78d22c92cd74')
        throw new Error('Unexpected legacy report digest');
      excluded_ids.push(...batch.slice(0, 3).map(row => row.observation_id));
    }
    rows.push(...batch.slice(i === 0 ? 3 : 0));
    return { path: sources[i], sha256 };
  });
  if (rows.some(row => excluded_ids.includes(row.observation_id))) throw new Error('duplicate legacy ID');
  return { source_reports, excluded_ids, hourly: summarizeProviderObservations(rows) };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const result = replay(sources.map(path => readFileSync(new URL('../' + path, import.meta.url))));
  console.log(JSON.stringify(result, null, 2));
}
