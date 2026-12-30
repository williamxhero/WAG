# 2026-12-28 bounded live Provider observations

Six single-attempt provider calls were made with the existing authenticated runtime, secret environment file, tariff confirmation and persistent budget ledger. Each provider received one general query (`q008`) and one news query (`q026`). No retry or fallback was used. One earlier Baidu invocation was retained as a preflight failure because the ephemeral process lacked an enable flag. It sent no HTTP request and reserved no funds. The later enabled Baidu `q026` call was a first send for that query.

| Provider | Query | Outcome | Results | Elapsed / headers | Reservation |
| --- | --- | --- | ---: | ---: | ---: |
| Baidu | `q008` general | success | 10 | 309 / 271 ms | ¥0.00 |
| Baidu | `q026` news | success | 10 | 735 / 643 ms | ¥0.00 |
| Aliyun | `q008` general | success | 10 | 510 / 507 ms | ¥0.01 |
| Aliyun | `q026` news | success | 10 | 505 / 502 ms | ¥0.01 |
| Tencent | `q026` news | invalid response, `Response.Pages` absent | 0 | 209 / 207 ms | ¥0.03 |
| Tencent | `q008` general | invalid response, `Response.Pages` absent | 0 | 274 / 272 ms | ¥0.03 |

All six sends received HTTP responses. The Tencent diagnostics expose response keys `RequestId`, `Query`, and `Version`, with `Pages` undefined. Both failures were retained and neither was retried. The full sanitized observation IDs and timestamps are in the [machine-readable evidence](spec138-provider-live-observations-20261228.json).

The read-only ledger snapshot after these calls reported ¥0.35 reserved against the ¥10.00 monthly cap. Totals were Baidu 7 calls / ¥0.00, Aliyun 8 calls / ¥0.08, Tencent 9 calls / ¥0.27. This is reservation accounting, not provider billing settlement.

The calls ran in isolated transient processes as the gateway service user. They loaded the existing environment file and received only per-process enable and tariff-confirmation overrides. No persistent service environment or gateway configuration changed.

This is connectivity and parser evidence across two fixed queries. It does not establish provider relevance or publication-date quality, adequate time-series supply, Tencent success, or monthly settlement acceptance. The target release remains committed with admission available and public readiness degraded. No SearXNG search or egress probe was performed.
