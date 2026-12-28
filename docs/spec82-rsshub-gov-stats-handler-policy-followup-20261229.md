# NBS route handler and policy follow-up — 2026-12-29

## Scope

This review is limited to `/gov/stats/sj/zxfb` at pinned RSSHub commit `acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6`. It binds the exact handler bytes, the prior HTTPS robots response and the previously reviewed site statement. No list, article, RSSHub route or feed was requested.

## Handler behavior

The pinned [`lib/routes/gov/stats/index.tsx`](https://raw.githubusercontent.com/DIYgod/RSSHub/acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6/lib/routes/gov/stats/index.tsx) is 6,364 bytes with SHA-256 `8a6e08612e306a1531bc7181f4aadb31a11390fd0103d60f483b12770822d6cf`. It defaults to 15 entries, requests the HTTP site root and `/sj/zxfb/`, parses detail links, then requests detail pages and extracts article HTML, attachments and dates. Relevant source lines are 81–100, 111–124 and 146, 157–165.

## Policy evidence and decision

The observed `https://www.stats.gov.cn/robots.txt` response was HTTP 404 with 153 bytes and SHA-256 `6807c84bf35d67496e020c1528303b87d4759933c09817e514a7159ac689d352`. This is an HTTPS observation. The handler uses HTTP, so this does not determine HTTP robots policy. A missing robots file would not grant permission in any event. No HTTP robots request was made.

The reviewed [site terms](https://www.stats.gov.cn/wzgl/202302/t20230217_1912857.html) allow conditional quotation of public news or reference information with attribution, while excluding third-party or restricted material. They do not establish permission for automated full-HTML and detail-page aggregation or redistribution.

Decision: keep the route disabled. No sampling or source access was performed. The machine-readable evidence records the digests and scope limits.
