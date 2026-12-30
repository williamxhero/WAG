# SPEC60 news-pool live sampling, 2026-12-30

A bounded 20-query serial sample used fixed Chinese queries with explicit
`categories=news` and `language=zh-CN` on `yosef-server`. The run recorded
p50 `1755 ms`, p95 `2861 ms`, 5 complete protected queries, and 4 queries with
at least two responsive engines. It therefore failed the quality gate. Both
`chinaso news` and `yandex` produced results in five queries, then both mostly
returned `engine_rate` refusals. One ChinaSo response was empty.

The 40 engine observations include 29 rate refusals (15 Yandex, 14 ChinaSo)
and 11 admissions. Two admissions recorded a new connection. The other nine
recorded zero new connections and the saved sample omits HTTP attempt counts.
Those nine cannot establish whether a request used an existing connection.
The four dual-engine responses describe returned results only. They cannot
establish four independent pairs of new connections. No further calls were
made for this breakdown.

Receipt SHA-256 is `6907c71bccdbc76ee9391fef800e161e43968a29a887e530616780d5cb22d449`. No paid provider, release claim, or source-permission operation was performed.
