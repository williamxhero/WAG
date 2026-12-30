# STA route handler and policy follow-up — 2026-12-29

## Scope

This review covers `/gov/chinatax/latest` at RSSHub commit `acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6`. It reads pinned handler source and makes one HTTPS robots request to the actual handler host. No tax-law list, article, RSSHub route or feed was requested.

## Handler behavior

The pinned [`lib/routes/gov/chinatax/latest.ts`](https://raw.githubusercontent.com/DIYgod/RSSHub/acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6/lib/routes/gov/chinatax/latest.ts) is 2,005 bytes with SHA-256 `6e1d83be8df3f4439f7f2e280a38776cabbf4051e05e989711c90abf36ed251d`. It uses `fgk.chinatax.gov.cn`, selects at most 10 entries with `.slice(0, 10)` on line 45 from `/zcfgk/c100027/list.html`, then resolves the selected details concurrently through `cache.tryGet` and includes full `.arc_cont` HTML in descriptions. Relevant source lines are 33–63.

## Robots and homepage candidate

`https://fgk.chinatax.gov.cn/robots.txt` returned HTTP 404, 118 bytes, and SHA-256 `b0b0fadb436530e81236a3d97058fc501d732eb24768845c5e97ac8ac3c32176`. A missing robots file does not grant permission.

The remaining homepage-link inventory for `www.chinatax.gov.cn` has a broad-keyword candidate pointing to a policy and law search listing. That publisher homepage host differs from the handler's `fgk.chinatax.gov.cn` host. The link is not site terms or a copyright statement, and no terms page was reviewed.

## Decision

Keep the route disabled. No source permission for collection or full-HTML redistribution was established.
