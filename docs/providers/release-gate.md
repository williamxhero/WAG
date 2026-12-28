# Provider release gate

The release gate is an offline contract check for the three provider adapters.
Run it from a checkout with the locked Node runtime.

```bash
bash scripts/provider-release-gate.sh
```

The gate uses synthetic responses shaped like the documented Baidu, Aliyun and
Tencent envelopes. Each adapter is exercised independently. The assertions
retain provider attribution, `claimed` date status and an HTTPS source URL.
The same run checks the Baidu zero-cost rule, the Aliyun and Tencent monthly
reservations, the global 1000-cent monthly ceiling, and a UTC month rollover.

The release coordinator runs this gate with the staged modules and target
Node executable during preparation. It stores the validated receipt under
`versions.provider_gate` in the transaction provenance. Candidate validation
runs the gate again before activation and commit. Missing, incomplete or
changed receipts prevent promotion. Prepare a new candidate for earlier
transactions that lack this receipt.

`monthly_cents` covers the three synthetic adapter calls. The separate
`budget_checks` exercise Baidu's 50th daily reservation and refusal of the
51st, exact exhaustion of each 500-cent paid allowance,
reopening the temporary ledger before midnight UTC, and starting the next
month with zero usage. A three-cent aggregate cap in the new month tests
cross-provider refusal while both providers have remaining allowance.

The `settlement` check uses the same temporary ledger and three synthetic
statements. It reconciles 500 cents for each paid provider, then shifts
one cent from Tencent to Aliyun. This second extract must require review
even though the total remains 1,000 cents. A missing Baidu statement must
also stop reconciliation. The gate compares ledger bytes before and after
these checks. CI and the release coordinator validate the same receipt,
including field types and duplicate fields. The CI artifact retains the
validated fields under `provider_gate` in `suites/provider.json`.

The gate performs no network request and reads no credentials. Its output is
offline engineering evidence. It does not prove live provider supply, account
billing, page-level publication evidence, or production acceptance.

## Reconcile a closed UTC month

Use the installed Node runtime and the same service account as the gateway.
The command opens the existing ledger read-only. It never initializes a
ledger, dispatches a search, changes a reservation or refunds an allowance.

```sh
cd /data/web-access-gateway
runtime/node/bin/node runtime/gateway/provider-month.mjs 2026-11 /private/wag-billing/2026-11
```

Keep the three original statements in a private directory outside the
repository as `baidu.statement`, `aliyun.statement` and `tencent.statement`
(up to 32 MiB each). Include evidence for free usage too. Review the full
month, filter to WAG activity and align billing times with UTC. If the
invoice period cannot be aligned or settlement is pending, leave acceptance
open. Save the reviewed totals in UTF-8 `settled.csv` with this header.

```csv
utc_month,provider,settled_cny_cents,statement_sha256
```

Add exactly one row for each of `baidu`, `aliyun` and `tencent`. Use the
requested YYYY-MM, integer CNY cents and the lowercase SHA-256 of that
provider's original statement. The command checks these file bindings.
It relies on the reviewer for authenticity, completeness and the amounts.

Exit 0 means each extracted charge fits both the provider and global limits
and its own reservations, reserved totals cover the current minimum per call,
and reservation counts fit the current UTC day and month limits.
Exit 2 returns a report with a discrepancy. Check
`within_limit` separately from `covered_by_reservations`. A positive
`difference_cents` means settlement exceeded reservations for that provider.
Negative differences can occur after failed calls or conservative rounding.
Exit 1 means the evidence or ledger could not be evaluated. Missing evidence
must never be replaced with a zero charge.

`within_call_limits` compares retained reservations with current call limits
independently of the settled amount. Review each provider's
`peak_daily_reservations`, `days_over_limit`, `daily_call_limit` and
`monthly_call_limit`. A null monthly call limit leaves the spending cap in
force. Historical Baidu records can exceed 50 reservations on a UTC day or
1,500 in a UTC month even with a zero bill. Either discrepancy requires
review and suppresses the proposed allocation. Counts include failed calls
and do not establish the number of requests billed by the provider.

The read-only `next_allocation` section identifies the following UTC month.
If any statement exceeds its limit or its reservations, the proposal is null.
The same applies to a positive `reservation_shortfall_cents`. This field
compares each provider's monthly total with the current per-call minimum.
Older Tencent records can contain two cents per call. Closed months retain
those amounts and report any gap against three cents per call, even when
settlement fits the original reservation. Totals cannot establish individual
call prices. An active month below this minimum still blocks all dispatches.
Otherwise the report retains the CNY 5 ceiling for each paid provider and
zero for Baidu. The combined ceiling is CNY 10. When a paid provider has too
little left for one more reservation, `exhausted_providers` lists it for review.
Unused credit cannot raise the other provider's ceiling. Review the preceding
month's quality and failures as well as usage. Retained reservations include
failed requests. The report never applies a change to the ledger or runtime.

## Fixed provider observations

The optional observation mode uses the existing single-provider canary, credentials,
tariff checks and persistent ledger. It can incur a charge. Only run it within an
approved sampling window and budget. The syntax is
`node scripts/provider-canary.mjs --observe PROVIDER QUERY_ID --confirm-send`.
Select one of `baidu`, `aliyun` or `tencent` and one fixed baseline ID,
`q008` (general) or `q026` (news). There is no scheduler, retry or fallback.
Stop on a refusal, challenge, rate limit or lock contention. Retain the single
JSON record even on a nonzero exit. The normal canary output remains unchanged.

To combine saved observations offline, run
`node gateway/search-quality-probe.mjs --provider-supply first.json second.json`.
Keep observations from different deployments separate. The report rejects
duplicate observation IDs and groups by provider, fixed query and UTC hour.
An attempt begins at invocation of the HTTP client. It does not prove receipt
by the provider. The headers percentiles cover responses only. Total latency
includes parsing and cleanup, and also counts failed attempts. Success means a
nonempty parsed response. A cache hit, budget refusal or disabled provider never
contributes to either latency or success. The API contracts expose throttling,
so the report counts it separately and leaves CAPTCHA rate unknown. A positive
reservation alone cannot establish an attempt or a settlement.

Successful nonempty HTTP observations include optional `e4counts`. Each result
with a nonblank provider date contributes to `claimed`, all others to `unknown`.
The hourly summary counts only observations carrying these fields. Compare
`e4counts.observations` with `nonempty` to identify gaps in older samples.
The summary omits this section when no counts were recorded. These counts
measure availability of date claims. Accuracy and strict-day eligibility
still require independent publisher evidence.

### Audit planned hours offline

Save the expected series and UTC window in a private plan before evaluating
coverage. For example, this plan expects two hours for each fixed query.

```json
{
  "start": "2026-12-20T23:00:00.000Z",
  "end": "2026-12-21T01:00:00.000Z",
  "series": [
    {"provider": "baidu", "query_id": "q008"},
    {"provider": "baidu", "query_id": "q026"}
  ]
}
```

Run `node gateway/search-quality-probe.mjs --provider-supply --coverage plan.json first.json second.json`.
For native engines use `--supply --coverage plan.json probe.json`. Include
`gateway_host` at the top level of the native plan and identify each series
with `engine`, `category`, `params_sha256`, `config_digest`, `registry_digest`
and `artifact_digest` from the intended release and fixed query. The ordinary
`--supply` report shows these fields in each hourly bucket.

Both commands work without credentials or saved reports. The window includes
the start and excludes the end. Each series partitions the expected hours into
hours with at least one confirmed attempt, recorded hours without one, and
missing hours. Missing intervals use the same end convention. Review
`excluded_buckets` for other series, versions or hours. Missing intervals
carry no inferred rates and do not authorize retries.
