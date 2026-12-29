# Three-provider single-call observation — 2026-12-29 local date

The WAG canary from `f924b8ed55363acdae401794ac5ce1e3bd7c8177` ran four times on the target host. The first Baidu invocation stopped before dispatch because the temporary source lacked jsdom. After matching the gateway lockfile digest and linking deployed dependencies, the operator invoked Baidu again. Each provider sent one request using the existing protected credential file and persistent ledger.

The operator set the corresponding provider enable flag and `WAG_SEARCH_PROVIDER_TARIFF_CONFIRMED=1` for the canary processes without independently verifying tariffs or invoices. The gateway environment, release pointer, and service process were unchanged.

| Provider | Query ID | Result | Count | Elapsed | Reserved |
| --- | --- | --- | ---: | ---: | ---: |
| Baidu | q026 | configuration error before dispatch | 0 | — | ¥0.00 |
| Baidu | q026 | success | 10 | 559 ms | ¥0.00 |
| Aliyun | q026 | success | 10 | 527 ms | ¥0.01 |
| Tencent | q026 | invalid response | 0 | 239 ms | ¥0.03 |

Tencent sampling had previously stopped. This separate request returned the sanitized response keys `RequestId`, `Query`, and `Version`, with no `Response.Pages`. Sampling stopped again. No automatic retry or fallback occurred.

The read-only ledger moved from 42 to 46 reserved cents for December 2026. Daily counts moved from Baidu 8, Aliyun 8, Tencent 5 to 9, 9, and 6. These are budget reservations, not settled charges. All three requests used the same fixed news query ID. Result content and credentials were not retained.

This is a standalone provider canary. It is not tied to a protected release attempt and does not establish relevance, publication-date quality, multi-hour coverage, or month-end settlement. The evidence details and exact observation IDs are in [`spec138-provider-single-call-20261229.json`](spec138-provider-single-call-20261229.json).
