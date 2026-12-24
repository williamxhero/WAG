# Bounded protected route-probe increment

This is a partial live increment for #128, not a completed baseline or quality acceptance. Each `*.json` probe file is a compact UTF-8 transcription of the sanitized machine report fields returned by one `--authorized-live --baseline-pair` execution. The runner output was observed in the owner session and contains no raw result URLs or bodies. The saved reports preserve its values but not the original stdout whitespace bytes. `batch-summary.json` is the output of `scripts/spec82-p0-baseline-score.py --batch` over those six saved reports.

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
| bing | q001 | No parsed results, 0.251 s | No parsed results, 0.210 s | Both `redirect_refused`, with no redirect follow-up |

The batch summary counts 14 planned arms, 12 attempted arms, 2 skipped arms, and 0 unknown arms. Proxy arms reserve two requests for CONNECT and GET. The observed totals are 18 underlying reservations across the six attempted pairs. The `engine_rate` refusal on q029 was respected, with no retry during the protected window. q030 was attempted only after those earlier reservations had aged beyond the documented rolling 60-second window and the ledger admitted the new pair. No CAPTCHA, unfinished attempt, lock error, or unknown send was reported. Quark was not sampled because its approved registry entry remains `live_hold=true`.

## Limits and next work

The batch is partial. It covers only 1 of 40 general/news corpus IDs for Yandex and Bing, 4 of 40 IDs for ChinaSo including the refused pair, and none for Quark. Ten `strict_day` historical-date IDs remain unevaluated because they need publisher-page evidence. These one-sample parser observations do not establish the normal production processor, relevance, date correctness, provider supply, or final public readiness. The next ChinaSo probe must respect the protection ledger's engine-rate refusal window and may only resume after the existing store admits it. No override or route change is authorized by these records.
