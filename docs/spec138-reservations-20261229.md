# December provider reservations through 2026-12-29 07:12 UTC

A read-only query of the existing WAG budget ledger found **36 reservations
and 46 CNY cents reserved**. The daily and monthly counters agree. This
covers five active UTC days in an open month. The [receipt](spec138-reservations-20261229.json)
contains aggregate counters and references to the reviewed evidence.
No upstream request, credential read, refund, service change or budget
initialization occurred.

| UTC day | Baidu | Aliyun | Tencent | Cents attributed from receipts |
| --- | ---: | ---: | ---: | ---: |
| Dec 17 | 0 | 0 | 1 | 3 |
| Dec 19 | 1 | 2 | 0 | 2 |
| Dec 22 | 0 | 0 | 2 | 6 |
| Dec 27 | 2 | 2 | 2 | 8 |
| Dec 28 | 9 | 9 | 6 | 27 |
| Total | 12 | 13 | 11 | 46 |

The database stores daily counts and monthly amounts. The amounts by day
come from the reviewed receipts. Monthly reserves were 0, 13 and 33 cents
respectively. They fit the individual limits and the 1,000-cent shared limit.
The highest daily counts were 9, 9 and 6 respectively. Failed responses
retain their reservations.

## Evidence coverage

- [Dec 17](https://github.com/williamxhero/WAG/issues/138#issuecomment-7804314253)
  and [Dec 19](providers/adapter-contract.md) account for the first four
  reservations. The latter report uses Dec 20 local time. Its GitHub posts,
  ledger days and monthly increments agree on Dec 19 UTC.
- Two Dec 22 Tencent reports record [the first response](https://github.com/williamxhero/WAG/issues/138#issuecomment-7957700424)
  and [a later diagnostic](https://github.com/williamxhero/WAG/issues/138#issuecomment-7958804693).
  The [Dec 27 preflight](https://github.com/williamxhero/WAG/issues/138#issuecomment-8121568804)
  found six reservations and 11 cents cumulative.
- The [first Dec 27 batch](https://github.com/williamxhero/WAG/issues/138#issuecomment-8123357857)
  brought the total to 15 cents. The [second](provider-canary-receipt-20261227.md)
  brought it to 19. The deployed modules differed from the PR head.
- The [early Dec 28 batch](https://github.com/williamxhero/WAG/issues/138#issuecomment-8137039772)
  and [06:49 batch](https://github.com/williamxhero/WAG/issues/138#issuecomment-8142054978)
  add six distinct observation IDs. The [subsequent ledger read](https://github.com/williamxhero/WAG/issues/138#issuecomment-8149114381)
  reported 18 reservations and 27 cents.
- Five archived reports account for the remaining 18 sends and three
  unsent observations. Running totals after the spending batches were
  35, 40, 42 and 46 cents. Three sends lack a start time. Their reservation
  dates come from the recorded attempt times. They remain excluded from
  the existing hourly report.

The ten reviewed GitHub comments describe 18 reservations. Six have public
observation IDs. For the other twelve, only aggregate agreement can be
checked. The ledger has no per-request identifiers. UTC comment dates are
used only where activity and counter movements support the day attribution.
No comment supplied a synthetic start time or an extra hourly group.

### Conflicting narrative

[One Dec 28 comment](https://github.com/williamxhero/WAG/issues/136#issuecomment-8137173033)
describes a further Tencent q026 observation. It has no observation ID
or distinct ledger checkpoint. Between 19 and 27 cents the two documented
batches already account for two Aliyun and two Tencent reservations. The
daily and monthly counters leave no additional Tencent reservation to
assign. This comment remains unallocated. The available evidence cannot
distinguish a repeated description from a missing accounting record.

## Verification

The target service account used Node 22.23.2 and a temporary copy of the
two modules identified in the receipt. The read-only SQLite transaction
validated the high-water clock and daily totals before returning both sets
of counters. The ledger SHA-256 was identical before and after the read.
An earlier independent read with the installed budget module yielded the
same counters and hash. The temporary copy was removed.

Run `node scripts/spec138-reservations.mjs` to check the five archived
report hashes, distinct IDs, reviewed increments, intermediate snapshots,
daily counts and final provider totals. Supply a private UTF-8 NDJSON file
as the only argument to verify the eleven GitHub sources too. Each record
needs the original `html_url`, `created_at` and `body`. The checker
normalizes CRLF to LF before hashing. The eleven source checks passed on
the export reviewed here. The command never fetches comments or contacts
a provider. Reviewer interpretation remains necessary for the amounts and
day assignments.

The retained November ledger has zero reservations. The checked billing
and budget directories supplied no reviewed statements. No settled charge
is inferred for either month. December still needs the [closed-month
procedure](providers/release-gate.md#reconcile-a-closed-utc-month) and
authentic statements from all three providers. The comparison does not
establish Tencent success, account tariffs, release-bound supply, or P1
quality. Tencent sampling remains stopped.
