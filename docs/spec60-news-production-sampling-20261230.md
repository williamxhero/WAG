# SPEC60 news-pool live sampling, 2026-12-30

A bounded 20-query serial sample used fixed Chinese queries with explicit
`categories=news` and `language=zh-CN` on `yosef-server`. The run recorded
p50 `1755 ms`, p95 `2861 ms`, 5 complete protected queries, and 4 queries with
at least two responsive engines. It therefore failed the quality gate. Both
`chinaso news` and `yandex` produced results in five queries, then both mostly
entered `engine_rate` cooldown. One ChinaSo response was empty.

Receipt SHA-256 is `6907c71bccdbc76ee9391fef800e161e43968a29a887e530616780d5cb22d449`. No paid provider, release claim, or source-permission operation was performed.
