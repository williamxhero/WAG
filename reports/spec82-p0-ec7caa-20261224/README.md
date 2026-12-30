# Protected general and news pairs on ec7caa

On 2026-12-24 at approximately 18:53 UTC, one general query ran through the isolated route probe from WAG `e7a03ab45b67f4a2be51e8795f0c24413a013b73`. The current production release remained `runtime-g0mo4rjp`. The coordinator verified its retained pin, installed inventory and gateway binding. Native admission was available. The staged probe used Python 3.12 with `-I -S -B`, the canonical protection store and the approved local HTTP proxy on port 7890. The earlier [preflight failure](../spec82-p0-baseline-20261224/yandex-q008-operator-note.md) remains excluded.

| Route | Parsed results | Seconds | Reservations | Connections | HTTP attempts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct | 10 | 1.861 | 1 | 1 | 1 |
| Proxy | 10 | 1.765 | 2 | 1 | 2 |

The [original report](yandex-q008.json) has SHA-256 `d7822656bc1a8c67b2c8784c80efa649d5cff9b5e31aeb00f728bef6bead984c`. Manifest SHA-256 was `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`. The earlier batch used a different artifact. Reproduce this [partial batch](batch-summary.json) from this directory with `python ../../scripts/spec82-p0-baseline-score.py --batch bing-q008.json chinaso-q026.json yandex-q008.json yandex-q026.json`.

## Follow-up on the same release and artifact

At 18:56–18:57 UTC the same probe ran q026 on two engines. Both routes returned 10 parsed items on [ChinaSo News](chinaso-q026.json) (295 and 240 ms), and 15 on [Yandex](yandex-q026.json) (2024 and 1913 ms). The news category on Yandex uses its web parser. No publication dates were verified.

The [Bing q008 probe](bing-q008.json) used WAG `7808e5b696296846a90d7ceda6b57ac4beb180cf`. Production omitted the category key. Offline validation resolved the pinned parser's default categories to general and web. Direct returned `redirect_refused` after one HTTP attempt in 228 ms. The probe followed no redirect, aborted the proxy arm before reservation and stopped sampling.

Across four pairs, seven arms attempted connections and consumed ten reservations including proxy CONNECT. Three pairs had results on both routes. The fourth has no comparable proxy measurement. No deadline was exceeded. These two distinct queries cannot establish route superiority, end-to-end relevance, publication dates or gateway readiness. Quark remained held.
