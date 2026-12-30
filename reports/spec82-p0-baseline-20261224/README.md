# Bounded protected route-probe increment

This is a partial live increment for #128, not a completed baseline or quality acceptance. Each `*.json` probe file is a compact UTF-8 transcription of the sanitized machine report fields returned by one `--authorized-live --baseline-pair` execution. The runner output was observed in the owner session and contains no raw result URLs or bodies. The saved reports preserve its values but not the original stdout whitespace bytes. `batch-summary.json` is the output of `scripts/spec82-p0-baseline-score.py --batch` over the 12 saved pairs (only `*-q*.json`, with LF line endings).

## Bound identities

- WAG adapter and route-probe source: merged main commit `8734ea0be258a815a60d88ce790eee0f167fb05a`.
- SearXNG source revision: `f8ce4874219ee07d1028ca676e14183971291507`.
- Production artifact digest: `138dd978a84776f460cdf83961393082bf2be141b5fa3a19f0e494349544ade8`.
- Production manifest SHA-256: `c00ac3eec1d522f281a8cccc49a7d887735119771019290560701166205209b8`.
- Fixed corpus SHA-256: `cb5465f450cdaf4d19db5a2ac6727a62fd280229d03eea6a6685e94659de77c2`.
- Invocation interpreter: target `/usr/bin/python3.12 -I -S -B`.
- Every pair used the explicit local HTTP proxy route `http://127.0.0.1:7890` for the proxy arm. Engine settings passed to the parser were reduced to the approved engine identity, category, and reviewed parser profile. Production settings and the manifest were not changed.

## Observed outcomes

| Engine | Query | Direct | Proxy | Interpretation |
| --- | --- | --- | --- | --- |
| chinaso news | q026 | 10 results, 0.456 s | 10 results, 0.235 s | Both `ok` |
| chinaso news | q027 | 10 results, 0.384 s | 10 results, 0.362 s | Both `ok` |
| chinaso news | q028 | 3 results, 0.293 s | 3 results, 0.323 s | Both `ok` |
| chinaso news | q029 | 0 requests | 0 requests | Both arms refused as `engine_rate` before reservation. Expansion for this engine stopped. |
| chinaso news | q030 | 10 results, 0.382 s | 10 results, 0.363 s | Both `ok` after the preceding reservations had aged beyond the documented 60-second engine window |
| yandex | q001 | 10 results, 1.862 s | 10 results, 2.970 s | Both `ok`, no deadline breach |
| yandex | q002 | 10 results, 2.239 s | 10 results, 1.938 s | Both `ok` |
| yandex | q003 | 10 results, 1.987 s | 10 results, 2.131 s | Both `ok` |
| yandex | q004 | 10 results, 2.524 s | 10 results, 1.993 s | Both `ok` |
| yandex | q005 | 0 requests | 0 requests | Both refused as `engine_rate` before reservation |
| yandex | q006 | 15 results, 2.045 s | 15 results, 2.368 s | Both `ok` |
| bing | q001 | No parsed results, 0.251 s | No parsed results, 0.210 s | Both `redirect_refused`, with no redirect follow-up |

The original 12 saved pairs contain 24 planned arms, 20 attempted and reserved arms, four skips and zero unknowns. The ten attempted pairs account for 30 reservations including proxy CONNECT and GET. The two rate refusals are included in ID coverage and excluded from attempted-arm rates.

## Limits and next work

Saved IDs out of 40 general/news queries per engine total six for Yandex, five for ChinaSo, one for Bing and zero for Quark. Quark remains on live hold. The ten historical strict-day queries require publisher-page evidence. These parser samples cannot establish production supply, relevance, date correctness or public readiness.

A separate Yandex q007 run reported an unfinished proxy attempt. Its complete receipt is absent from this batch. The zero unknowns above apply only to the saved files. Keep q007 separate pending reconciliation through the shared protection ledger.

A later authorized Yandex q008 pair invocation exited with input_or_storage_error before starting the probe worker. The deployed release omitted the frozen corpus because its source was under reports/, a protected release path. The exception occurred before native ledger access or transport startup, so the invocation sent zero requests and made zero reservations. It remains excluded from scoring. The corpus is now a required eval/ release artifact with an offline installed-path test. See yandex-q008-operator-note.md.
