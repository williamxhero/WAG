# Protected Yandex q008 pair

On 2026-12-24 at approximately 18:53 UTC, one general query ran through the isolated route probe from WAG `e7a03ab45b67f4a2be51e8795f0c24413a013b73`. The current production release remained `runtime-g0mo4rjp`. The coordinator verified its retained pin, installed inventory and gateway binding. Native admission was available. The staged probe used Python 3.12 with `-I -S -B`, the canonical protection store and the approved local HTTP proxy on port 7890. The earlier [preflight failure](../spec82-p0-baseline-20261224/yandex-q008-operator-note.md) remains excluded.

| Route | Parsed results | Seconds | Reservations | Connections | HTTP attempts |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct | 10 | 1.861 | 1 | 1 | 1 |
| Proxy | 10 | 1.765 | 2 | 1 | 2 |

The [original report](yandex-q008.json) has SHA-256 `d7822656bc1a8c67b2c8784c80efa649d5cff9b5e31aeb00f728bef6bead984c`. Manifest SHA-256 was `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`. The earlier batch used a different artifact. Reproduce this [partial batch](batch-summary.json) independently with `python scripts/spec82-p0-baseline-score.py --batch reports/spec82-p0-ec7caa-20261224/yandex-q008.json`.

Neither arm exceeded the deadline. One parser pair cannot establish route superiority, end-to-end relevance, publication dates or gateway readiness. No other engine or strict-day query was included.
