import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { isDeepStrictEqual } from 'node:util';
import { parseProtectionJson } from '../gateway/outbound-protection.mjs';
import { DEFAULT_GLOBAL_MONTHLY_CENTS, DEFAULT_PROVIDER_LIMITS } from '../gateway/provider-contract.mjs';
import { replay, sources } from './spec138-replay.mjs';

const names = ['baidu', 'aliyun', 'tencent'];
const perCall = { baidu: 0, aliyun: 1, tencent: 3 }; // Reviewed canary amounts in this archive.
const hash = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
const utc = value => typeof value === 'string' && Number.isFinite(Date.parse(value)) &&
  new Date(value).toISOString() === value.replace(/(?<=:\d\d)Z$/, '.000Z');
const check = ok => { if (!ok) throw new Error('Inconsistent reservation evidence'); };

// An optional local export can verify the public sources without embedding
// comment bodies in the report. Admission and day assignment remain reviewed.
export function checkReviewedComments(receipt, comments) {
  const byUrl = new Map();
  for (const comment of comments) {
    check(!byUrl.has(comment.html_url));
    byUrl.set(comment.html_url, comment);
  }
  for (const item of [...receipt.reviewed_comments, receipt.unallocated_comment]) {
    const original = byUrl.get(item.source);
    check(original && original.created_at === item.posted_at && typeof original.body === 'string' &&
      createHash('sha256').update(original.body.replaceAll('\r\n', '\n')).digest('hex') === item.body_sha256);
    for (const row of item.reservations ?? []) {
      if (row.observation_id !== null) check(original.body.includes(row.observation_id));
    }
  }
}

// Compare aggregate counter movements. The budget tables have no request IDs.
// A comment date here is a reviewed UTC day attribution, never a dispatch time.
export function reviewReservations(receipt, files) {
  const { ledger, reviewed_comments: comments, unallocated_comment: unallocated } = receipt;
  check(receipt.schema === 'wag.spec138.reservation-review.v1' && hash(receipt.unchanged_sha256) &&
    ['provider-budget.mjs', 'provider-contract.mjs'].every(name => hash(receipt.source_sha256[name])) &&
    unallocated.reservations === undefined &&
    ledger.schema === 'wag.provider-reservations.v1' && utc(ledger.observed_at) &&
    ledger.month === ledger.observed_at.slice(0, 7) && files.length === sources.length);
  const replayed = replay(files);
  check(isDeepStrictEqual(receipt.source_reports, replayed.source_reports));
  const daily = new Map();
  const seen = new Set();
  const ids = new Set();
  const totals = Object.fromEntries(names.map(name => [name, { reservations: 0, reserved_cents: 0 }]));
  let cents = 0, reviewed = 0, archived = 0, unsent = 0, latest = 0;

  function source(comment) {
    const id = /^https:\/\/github\.com\/williamxhero\/WAG\/issues\/\d+#issuecomment-(\d+)$/.exec(comment.source)?.[1];
    check(id && !seen.has(id) && hash(comment.body_sha256) && utc(comment.posted_at) &&
      Date.parse(comment.posted_at) <= Date.parse(ledger.observed_at));
    seen.add(id);
  }
  function add(when, { provider, reserved_cents: amount, observation_id: id }) {
    check(utc(when) && when.slice(0, 7) === ledger.month && Date.parse(when) >= latest &&
      Date.parse(when) <= Date.parse(ledger.observed_at) && names.includes(provider) && amount === perCall[provider]);
    latest = Date.parse(when);
    if (id !== null) {
      check(typeof id === 'string' && /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(id) &&
        !ids.has(id));
      ids.add(id);
    }
    const day = when.slice(0, 10);
    const key = day + '/' + provider;
    if (!daily.has(key)) daily.set(key, { day, provider, calls: 0 });
    daily.get(key).calls++;
    totals[provider].reservations++;
    totals[provider].reserved_cents += amount;
    cents += amount;
  }

  source(unallocated); // A separate narrative without an independently attributable counter movement.
  for (const comment of comments) {
    source(comment);
    const providers = new Set();
    check(comment.reservations.length > 0);
    for (const item of comment.reservations) {
      check(!providers.has(item.provider));
      providers.add(item.provider);
      add(comment.posted_at, item);
      reviewed++;
    }
    check(comment.global_after_cents === null || comment.global_after_cents === cents);
  }
  const reviewedIds = ids.size;
  const batches = files.map(bytes => parseProtectionJson(bytes));
  function checkpoint(day, name, calls, reserved, dailyCalls) {
    check(totals[name].reservations === calls && totals[name].reserved_cents === reserved &&
      (!day || daily.get(day + '/' + name)?.calls === dailyCalls));
  }
  function e4(s) {
    for (const name of names) checkpoint(s.day, name, ...s.monthly[name], s.daily[name]);
  }
  function controlled(s) {
    check(ledger.month === s.month && cents === s.global_monthly_reserved_cents);
    for (const name of names) checkpoint(s.daily_date, name, s.monthly_calls[name],
      s.monthly_reserved_cents[name], s.daily_calls[name]);
  }
  for (const [i, batch] of batches.entries()) {
    if (i === 1) check(batch.read_only_ledger.previous_snapshot_cny_reserved === cents / 100);
    if (i === 2) e4(batch.before);
    if (i === 4) controlled(batch.budget_before);
    for (const row of i === 3 ? [batch] : batch.observations) {
      check(!ids.has(row.observation_id));
      if (row.attempted_at === null) {
        check(row.reserved_cents === null || row.reserved_cents === 0);
        ids.add(row.observation_id);
        unsent++;
        continue;
      }
      add(row.attempted_at, row);
      archived++;
    }
    if (i === 0) {
      const s = batch.post_batch_ledger_snapshot;
      check(s.month === ledger.month && s.global_monthly_cents === cents);
      for (const name of names) checkpoint(null, name, s.providers[name].monthly_calls, s.providers[name].monthly_cents);
    }
    if (i === 1) {
      const s = batch.read_only_ledger;
      check(s.current_utc_month === ledger.month && s.total_reserved_cny === cents / 100);
      for (const name of names) checkpoint(s.current_utc_day, name, s.month_calls[name],
        s.month_reserved_cents[name], s.day_calls[name]);
    }
    if (i === 2) e4(batch.after);
    if (i === 4) controlled(batch.budget_after);
  }
  const rows = [...daily.values()].sort((a, b) => a.day.localeCompare(b.day) || a.provider.localeCompare(b.provider));
  check(isDeepStrictEqual(rows, ledger.daily) && isDeepStrictEqual(totals, ledger.providers) &&
    cents === ledger.reserved_cents && cents <= DEFAULT_GLOBAL_MONTHLY_CENTS);
  const withinLimits = rows.every(row => row.calls <= DEFAULT_PROVIDER_LIMITS[row.provider].dailyCalls) &&
    names.every(name => totals[name].reservations <= (DEFAULT_PROVIDER_LIMITS[name].monthlyCalls ?? Infinity) &&
      totals[name].reserved_cents <= DEFAULT_PROVIDER_LIMITS[name].monthlyCents);
  return { month: ledger.month, observed_at: ledger.observed_at, providers: totals, reserved_cents: cents,
    within_limits: withinLimits, settled_cents: null, reviewed, reviewed_with_id: reviewedIds,
    archived, archived_without_start: replayed.excluded_ids.length, archived_unsent: unsent,
    unallocated_comments: 1, hourly_groups: replayed.hourly.length };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const read = file => readFileSync(new URL('../' + file, import.meta.url));
  const receipt = parseProtectionJson(read('docs/spec138-reservations-20261229.json'));
  if (process.argv.length > 3) throw new Error('Expected at most one comment export');
  if (process.argv[2]) {
    const lines = readFileSync(process.argv[2], 'utf8').replace(/^\uFEFF/, '').trimEnd().split(/\r?\n/);
    checkReviewedComments(receipt, lines.map(line => parseProtectionJson(Buffer.from(line))));
  }
  const result = reviewReservations(receipt, sources.map(read));
  result.comment_bodies_checked = Boolean(process.argv[2]);
  console.log(JSON.stringify(result, null, 2));
  if (!result.within_limits) process.exitCode = 2;
}
