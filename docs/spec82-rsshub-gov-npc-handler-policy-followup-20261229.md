# NPC route handler and policy follow-up — 2026-12-29

## Scope

This review is limited to `/gov/npc/c12435` at pinned RSSHub commit `acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6`. It records the handler, protocol-specific robots observations and a homepage response used for navigation. No category listing, article, RSSHub route or feed was requested.

## Handler behavior

The pinned [`lib/routes/gov/npc/index.ts`](https://raw.githubusercontent.com/DIYgod/RSSHub/acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6/lib/routes/gov/npc/index.ts) is 2,908 bytes with SHA-256 `77f6ac726684cef52dfecd61a54e66d72e0bb8ac81e1d9b5998d1a7d0a243520`. The handler requests the HTTP category path `/npc/c2/${caty}/`, extracts all article links, and fetches non-PDF article pages with concurrency 3. It includes the full `#Zoom` HTML in feed descriptions. No explicit item maximum appears in this handler. Relevant source lines are 35–53, 54–80 and 82–88.

## Robots and permission

`http://www.npc.gov.cn/robots.txt` returned HTTP 200, 40 bytes, SHA-256 `fcccf55444d06a90bbe0d38e34f5bb200ed0e7a193f1c1f126415143ea4e8189`. Its only observed group was `User-agent: YisouSpider` with `Disallow: /`. The WAG review user agent can fetch the target category path under these rules. The separate HTTPS robots request did not yield an HTTP response. Neither observation grants content reuse permission.

The HTTP homepage redirected to `http://www.npc.gov.cn/npc/index.html`, which returned HTTP 200 and 87,720 bytes. No terms or copyright page was reviewed and no written permission was established. The route remains disabled because its dynamic article-content collection and redistribution scope is not authorized by the evidence gathered here.

## Decision

Keep the route disabled. No category, article, route or feed was sampled. The machine-readable report binds the handler, source map and response digests.
