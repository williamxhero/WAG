import { createHash } from 'node:crypto';
import { readFileSync, lstatSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { readClosedProviderMonth } from './provider-routing.mjs';
import { DEFAULT_GLOBAL_MONTHLY_CENTS, DEFAULT_PROVIDER_LIMITS } from './provider-contract.mjs';

const names = Object.keys(DEFAULT_PROVIDER_LIMITS);
const header = 'utc_month,provider,settled_cny_cents,statement_sha256';

// Review only. A retained reservation is a capacity signal, not proof of a useful answer.
function nextAllocation(month, providers) {
  const next = new Date(month + '-01T00:00:00Z');
  next.setUTCMonth(next.getUTCMonth() + 1);
  const days = new Date(Date.UTC(next.getUTCFullYear(), next.getUTCMonth() + 1, 0)).getUTCDate();
  const plan = { month: next.toISOString().slice(0, 7), applied: false, reason: 'review_discrepancy', limits_cents: null };
  if (Object.values(providers).some(p => !p.within_limit || !p.covered_by_reservations)) return plan;
  const costs = { aliyun: 1, tencent: 3 };
  const paid = Object.keys(costs);
  const limits = Object.fromEntries(names.map(name => [name, providers[name].limit_cents]));
  const exhausted = paid.filter(name => limits[name] - providers[name].reserved_cents < costs[name]);
  if (exhausted.length !== 1) return { ...plan, reason: 'retain_split', limits_cents: limits };
  const recipient = exhausted[0];
  const donor = paid.find(name => name !== recipient);
  const daily = name => DEFAULT_PROVIDER_LIMITS[name].dailyCalls * costs[name];
  // Never move more than one day of capacity or displace the donor's prior usage.
  const spare = limits[donor] - providers[donor].reserved_cents;
  // A review proposal must stay within the frozen per-provider and global caps.
  // The default paid allowances are already at the per-provider ceiling, so
  // this also makes an exhausted provider retain its split instead of creating
  // an impossible >500-cent recommendation.
  const providerRoom = Math.max(0, DEFAULT_PROVIDER_LIMITS[recipient].monthlyCents - limits[recipient]);
  const globalRoom = Math.max(0, DEFAULT_GLOBAL_MONTHLY_CENTS - Object.values(limits).reduce((sum, value) => sum + value, 0));
  const available = Math.min(spare, daily(recipient), daily(recipient) * days - limits[recipient], providerRoom, globalRoom);
  const transfer = Math.floor((limits[recipient] + available) / costs[recipient]) * costs[recipient] - limits[recipient];
  if (transfer <= 0) return { ...plan, reason: 'retain_split', limits_cents: limits };
  limits[donor] -= transfer;
  limits[recipient] += transfer;
  return { ...plan, reason: 'reservation_capacity', limits_cents: limits, recipient, transfer_cents: transfer };
}
function digest(file, limit) {
  const stat = lstatSync(file);
  if (!stat.isFile() || stat.size < 1 || stat.size > limit) throw new Error();
  const bytes = readFileSync(file);
  return { bytes, hash: createHash('sha256').update(bytes).digest('hex') };
}

// Reviewed extracts cover one complete UTC month of WAG usage, including
// zero-charge providers. The source files stay private and are never parsed.
export function reconcile(directory, month, options) {
  const manifest = digest(path.join(directory, 'settled.csv'), 4096);
  const lines = new TextDecoder('utf-8', { fatal: true }).decode(manifest.bytes)
    .replaceAll('\r\n', '\n').replace(/\n$/, '').split('\n');
  if (lines.shift() !== header || lines.length !== names.length) throw new Error();
  const bills = new Map();
  const hashes = new Set();
  for (const line of lines) {
    const fields = line.split(',');
    const [period, name, amount, hash] = fields;
    if (fields.length !== 4 || period !== month || !names.includes(name) || bills.has(name)
        || !/^(0|[1-9][0-9]{0,11})$/.test(amount) || hashes.has(hash)
        || digest(path.join(directory, name + '.statement'), 32 * 1024 * 1024).hash !== hash) throw new Error();
    bills.set(name, { settled_cents: Number(amount), statement_sha256: hash });
    hashes.add(hash);
  }
  const ledger = readClosedProviderMonth(month, options);
  const providers = {};
  let total = 0;
  for (const name of names) {
    const usage = ledger.providers[name];
    const bill = bills.get(name);
    const cap = DEFAULT_PROVIDER_LIMITS[name].monthlyCents;
    total += bill.settled_cents;
    providers[name] = { ...usage, ...bill, limit_cents: cap,
      difference_cents: bill.settled_cents - usage.reserved_cents,
      within_limit: bill.settled_cents <= cap, covered_by_reservations: bill.settled_cents <= usage.reserved_cents };
  }
  return { schema: 'wag.provider-month.v1', month, currency: 'CNY', basis: 'operator_reviewed_extract',
    extract_sha256: manifest.hash, providers, reserved_cents: ledger.reserved_cents, settled_cents: total,
    next_allocation: nextAllocation(month, providers),
    limit_cents: DEFAULT_GLOBAL_MONTHLY_CENTS, within_limit: total <= DEFAULT_GLOBAL_MONTHLY_CENTS
      && Object.values(providers).every(p => p.within_limit),
    covered_by_reservations: Object.values(providers).every(p => p.covered_by_reservations) };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const [month, directory] = process.argv.slice(2);
    if (process.argv.length !== 4 || !path.isAbsolute(directory)) throw new Error();
    const report = reconcile(directory, month);
    console.log(JSON.stringify(report));
    if (!report.within_limit || !report.covered_by_reservations) process.exitCode = 2;
  } catch {
    console.error('Cannot reconcile provider month. Check closed UTC month, private statements and ledger.');
    process.exitCode = 1;
  }
}
