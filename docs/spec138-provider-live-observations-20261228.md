# 2026-12-28 bounded live Provider observations

Three one-shot canaries were run against the active target using the existing authenticated Provider runtime, secret file, tariff checks, and durable ledger. Each invocation used only an ephemeral process environment override. No service environment or production configuration changed. Each provider received one HTTP attempt with no retry or fallback.

| Provider | Fixed query | Outcome | Results | Latency / headers | Reservation |
| --- | --- | --- | ---: | ---: | ---: |
| Baidu | `q008` (`OpenAI`) | success | 10 | 309 / 271 ms | ¥0.00 |
| Aliyun | `q008` (`OpenAI`) | success | 10 | 510 / 507 ms | ¥0.01 |
| Tencent | `q026` (news) | invalid response, `pages_array`, `Pages` undefined | 0 | 209 / 207 ms | ¥0.03 |

Observation IDs and timestamped safe diagnostics are in [machine-readable evidence](spec138-provider-live-observations-20261228.json). No provider response body, credential, or returned content was retained. The single fixed observation for each provider is connectivity and parser evidence. It does not satisfy the P1 multi-sample relevance/quality criteria. Tencent's invalid response remains unresolved. Monthly provider statements and the separate WAG ledger settlement check are still required for #138 month-settlement acceptance.

After the calls, the read-only WAG budget snapshot reported ¥0.31 reserved against the ¥10.00 monthly cap. Provider totals were Baidu 6 calls / ¥0.00, Aliyun 7 calls / ¥0.07, Tencent 8 calls / ¥0.24. Previous totals were ¥0.27, so these observations added ¥0.04. Reserved amounts are not settled charges.

The target's committed release remains admitted and core-healthy, while readiness remains degraded because public SearXNG search and egress have `public_unknown=true` and `evidence_unknown`. No public search or egress probe was made in this observation batch.
