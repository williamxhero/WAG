# Provider canary receipt — 2026-12-27

This is a sanitized owner-authorized production canary receipt. Calls used the
existing target credentials and the installed Node 22 runtime. No credential
values are included.

## Request

- Target: `yosef-server`
- Candidate runtime: `/data/web-access-gateway/releases/runtime-vgebr66o/candidate`
- Candidate reviewed revision: `ccaac4e2d10aa5616b1be776cc703802337b128d`
- Runtime: Node `v22.23.2`
- Query: `中华人民共和国国家统计局官网`
- Mode: `news`
- Time window: `day`
- Calls: one bounded canary per `baidu`, `aliyun` and `tencent`
- Budget limit: the existing ¥10/month ledger limit

## Results

| Provider | Status | Results | Claimed dates | Spend (CNY cents) |
| --- | --- | ---: | ---: | ---: |
| Baidu | `success` | 10 | 10 | 0 |
| Aliyun | `success` | 10 | 10 | 1 |
| Tencent | `invalid_response` | 0 | 0 | 3 |

Tencent retained the typed diagnostic

```json
{"stage":"pages_array","auth_success":null,"kind":"invalid_response","pages_type":"undefined","response_keys":["RequestId","Query","Version"]}
```

The canary did not reinterpret this as an empty or successful result.

## Budget receipt

The protected ledger readback after the three calls was

- month `2026-12`
- `globalMonthlyCents=19`
- Baidu `monthlyCents=0`, `monthlyCalls=3`
- Aliyun `monthlyCents=4`, `monthlyCalls=4`
- Tencent `monthlyCents=15`, `monthlyCalls=5`

The total remains below the authorized 1000-cent monthly ceiling. The receipt
does not claim provider-quality acceptance because Tencent failed its response
contract and this is a single query per provider.

The target candidate revision predates the current PR head and its deployed
runtime/module hashes were not reconciled to PR `4f2c158859306f64eefdf071d29a83f7cf6fcacd`.
These are valid target observations and budget evidence. They are not exact-head
live acceptance for the PR.
