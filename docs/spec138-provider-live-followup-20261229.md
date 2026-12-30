# Bounded live provider follow-up — 2026-12-28 UTC

## Scope

Five single-attempt canary observations ran on the target host under the gateway service account with the installed runtime, existing credential file and persistent provider ledger. Each request used the existing fixed general or news query. No retry or fallback was used, and credentials or result contents were not retained.

## Results

| Provider | Query | Outcome | Results | Elapsed | Headers | Reserved |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Baidu | q008 general | success | 10 | 300 ms | 256 ms | ¥0.00 |
| Baidu | q026 news | success | 10 | 443 ms | 408 ms | ¥0.00 |
| Aliyun | q008 general | success | 10 | 524 ms | 521 ms | ¥0.01 |
| Aliyun | q026 news | success | 10 | 579 ms | 576 ms | ¥0.01 |
| Tencent | q026 news | invalid response | 0 | 181 ms | 179 ms | ¥0.03 |

Tencent again returned a response without Response.Pages. Its sanitized diagnostic keys were RequestId, Query and Version. This fifth request is retained as a failed observation. Further Tencent canary calls are stopped pending diagnosis.

The read-only ledger shows December reservations of Baidu 9 calls / ¥0.00, Aliyun 10 calls / ¥0.10 and Tencent 10 calls / ¥0.30. Combined reservation is ¥0.40 against the authorized ¥10.00 cap. Daily counts on the target UTC date were 6, 6 and 5 respectively. These are reservations, not settled charges.

## Limits

This improves fixed-query connectivity and latency samples for Baidu and Aliyun. The canary does not retain result content, so these samples do not establish relevance or date quality. No provider billing statements were inspected. Tencent remains unsuccessful. Keep #138 open for multi-hour coverage, independent quality evaluation, Tencent response diagnosis and month-end settlement.
