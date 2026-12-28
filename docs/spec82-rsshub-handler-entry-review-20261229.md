# RSSHub candidate dispatch review, 2026-12-29

All 91 candidates have now had a static entry-point review against RSSHub commit `acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6`. None is enabled. The [54 remaining rows](spec82-rsshub-handler-entry-review-20261229.json) complement the 21 government routes, four CCTV routes, InfoQ and eleven other routes from the [initial path review](spec82-rsshub-route-source-robots-followup-20261228.json). Two government routes were already in that initial review.

The 54 rows break down as follows.

| Entry type | Count | Evidence |
| --- | ---: | --- |
| HTTPS with prior robots observation | 35 | Same-host observations linked by source and status in the row |
| HTTPS requiring a new lookup | 13 | [Nine distinct hosts](spec82-rsshub-additional-robots-20261229.json), six HTTP 200 and three HTTP 404 |
| HTTP | 4 | No HTTPS decision transferred to HTTP |
| No direct publisher entry | 2 | Handler behavior verified in the pinned networkless image |

The nine additional lookups used one serial HTTPS GET of `/robots.txt` per host with the repository audit client, no redirects and no publisher content requests. A missing robots file establishes no aggregation rights. A list URL alone cannot establish the policies of linked articles, media or API hosts.

## Confirmed preflight outcomes

The offline registry matches all 91 patterns. Running the actual handlers inside the pinned image with networking disabled established two exceptions.

* `/163/news/rank/whole/click/day` throws `InvalidParameterError` for the category before discovery. The upstream category `news` has a narrower scope. The original candidate remains intact.
* `/nbd/daily` sets a redirect to `/nbd/332`. A publisher-bound probe cannot follow a feed redirect. No approval is transferred to the target.

The article API for `/huxiu/article` is on `api-web-article.huxiu.com`. Its wildcard group disallows the entire site. Seven other exclusions come from the initial route review. The probe records holds before HTTP and retains the original denominator on resume. The PBC handler uses HTTP, so its HTTPS wildcard denial remains a caution and its HTTP policy remains unresolved. PBC stays disabled.

The remaining work includes source rights, dynamic dependency review, request frequency, page dates and live subscription evidence. No route has earned production credit from this review.
