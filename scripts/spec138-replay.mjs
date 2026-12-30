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
  'docs/spec138-provider-single-call-20261229.json',
];
const schemas = ['wag.spec138.provider-live-observations.v1', 'wag.spec138.provider-live-followup.v1',
  'wag.spec138.provider-e4-live.v1', 'wag.provider-observation.v1', 'wag.spec138.provider-controlled-sample.v1'];

function verifySample({ budget_before: before, budget_after: after, observations }) {
  const providers = ['baidu', 'aliyun', 'tencent'];
  const check = ok => { if (!ok) throw new Error('Invalid controlled sample or budget'); };
  const count = value => Number.isSafeInteger(value) && value >= 0;
  const day = before?.daily_date;
  check(typeof day === 'string' && day === after?.daily_date && before.month === day.slice(0, 7) &&
    before.month === after.month && observations.length === 4);
  for (const ledger of [before, after]) {
    for (const field of ['daily_calls', 'monthly_calls', 'monthly_reserved_cents']) {
      check(Object.keys(ledger[field] ?? {}).length === providers.length &&
        providers.every(provider => count(ledger[field][provider])));
    }
    check(count(ledger.global_monthly_reserved_cents) && ledger.global_monthly_reserved_cents <= 1000 &&
      providers.reduce((sum, provider) => sum + ledger.monthly_reserved_cents[provider], 0) === ledger.global_monthly_reserved_cents);
  }
  const [preflight, ...sends] = observations;
  check(preflight.provider === 'baidu' && preflight.status === 'provider_configuration_error' &&
    preflight.attempted_at === null && preflight.reserved_cents === 0);
  check(observations.every(row => row.query_id === 'q026' && row.started_at?.slice(0, 10) === day));
  for (const [i, provider] of providers.entries()) {
    const row = sends[i];
    check(row.provider === provider && row.attempted_at?.slice(0, 10) === day &&
      row.started_at <= row.attempted_at && row.response_received && count(row.reserved_cents) &&
      (provider === 'tencent' ? row.status === 'invalid_response' : row.status === 'success' && row.e4counts));
    for (const field of ['daily_calls', 'monthly_calls']) {
      check(after[field][provider] - before[field][provider] === 1);
    }
    check(after.monthly_reserved_cents[provider] - before.monthly_reserved_cents[provider] === row.reserved_cents);
  }
}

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
    if (i === 4) verifySample(data);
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
