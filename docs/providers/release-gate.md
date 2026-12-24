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
`budget_checks` exercise exact exhaustion of each 500-cent paid allowance,
reopening the temporary ledger before midnight UTC, and starting the next
month with zero usage. A three-cent aggregate cap in the new month tests
cross-provider refusal while both providers have remaining allowance.

The gate performs no network request and reads no credentials. Its output is
offline engineering evidence. It does not prove live provider supply, account
billing, page-level publication evidence, or production acceptance.
