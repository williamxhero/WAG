# NDRC route handler and policy follow-up — 2026-12-29

## Scope

This review covers /gov/ndrc/xwdt at pinned RSSHub commit acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6. It checks handler source and existing robots and homepage-link evidence. No category listing, article, attachment, RSSHub route or feed was requested.

## Handler behavior

The pinned source lib/routes/gov/ndrc/xwdt.ts is 3,230 bytes with SHA-256 423024fd2d2cf9b022409000bcd19b22fa8dfe94281e0e42b1adb8caefb0a73b. Its default category is xwfb. It requests a listing from www.ndrc.gov.cn, selects up to max(25, getRouteLimit(ctx, 25)) links by default, and fetches details with concurrency 3. Descriptions include .TRS_Editor or .article_con plus .attachment HTML. Publication dates are parsed from meta[name=PubDate]. Relevant lines are 51–90. The default selection has no fixed small cap.

## Robots and terms evidence

The existing root robots observation for the actual handler host www.ndrc.gov.cn returned HTTP 403 with HTML content, 144 bytes and SHA-256 362e76c407e00e5693d63102b5bcd20e4c6c61876dd15fe60e1378099d8e12c0. It does not provide a usable path policy.

The existing homepage inventory for ndrc.gov.cn records a transport error and no legal-link candidates. No terms or written authorization was established. No policy is inferred across the distinct publisher and handler hosts.

## Decision

Keep the route disabled. No source-specific collection or redistribution permission was established, and no route or content sample was made.
