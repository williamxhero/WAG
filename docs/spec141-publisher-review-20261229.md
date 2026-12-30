# Publisher checks and dispatch constraints, 2026-12-29

## Ten candidate routes

The [receipt](spec141-publisher-review-20261229.json) records seven HTTPS
homepages and three related pages. The earlier [namespace review](spec82-rsshub-terms-link-candidates-remaining-20261228.json)
had redirects or transport errors for the corresponding bare domains.
Each URL below received one serial GET from the deployment host with
`WAG-Source-Review/0.1`. The local workstation's DNS precheck had returned
nonpublic addresses and issued no HTTP requests. On the deployment host
the public address check and certificate validation succeeded.

The [handler host rules](spec82-rsshub-handler-robots-review-20261228.json)
and [additional observations](spec82-rsshub-additional-robots-20261229.json)
covered the exact HTTPS hosts. No applicable exclusion matched these
ten review paths. The checks followed no redirects, used no cookies,
credentials or proxies and fetched no scripts, feeds, article URLs or
publisher APIs. The client limited each response to 1 MiB. No response
was truncated. Only response metadata, digests and decisions are included.

| Candidate | Observation | Decision |
| --- | --- | --- |
| Jiemian lists 800, 801 and 65 | Homepage and [copyright statement](https://www.jiemian.com/about/copyright.html) returned 200. The statement requires written authorization to reproduce, display or use the site's content or services. Third-party rights remain with their owners. | No applicable agreement was found. Keep all three disabled. The list and detail helpers also depend on other endpoints. |
| Guancha headline | The homepage linked to an HTTP statement. The same path on the reviewed [HTTPS host](https://www.guancha.cn/about/Copyright.shtml) returned 200. The publisher restricts reuse of its own works and directs users to the original publishers for other works. | No permission for the full-content handler was established. No HTTP request or cross-host inference was needed. |
| PingWest status | The homepage and [about page](https://www.pingwest.com/about) returned 200. No applicable content license was identified. | Leave the state API and linked pages unqueried. |
| GeekPark | The www homepage returned 403. No later request was made to this publisher. | Stop. The response describes that homepage only. The handler starts on a different API host. |
| QbitAI news | The homepage returned 200. The about link included a query. No usable policy URL was retained. | The pinned handler parses native RSS and loads every uncached article, with three concurrent tasks. A limit on the output would not establish a request ceiling. |
| IT Home daily ranking | Homepage 200. A keyword match pointed to an article and was excluded from the review. | The handler reads every ranked link with three concurrent tasks. The saved rules exclude certain article paths and queries. Each dynamic link still needs review. |
| CLS telegraph and depth | Homepage 200. The statement and about links both used query parameters. Only their common path was recorded. | No clause was inferred from a label. Neither route was sampled. |

## Offline accounting

The [preflight command](spec82-subscription-probe.md#check-the-complete-catalog-offline)
uses the same direct-dispatch decisions as the probe. It reports eight
robots exclusions, five explicit [sampling holds](spec82-rsshub-terms-review-20261228.json),
three proxy-only entries, one unsupported rank category and one feed
redirect. All five terms decisions specifically withhold route sampling.
The probe records them locally with `publisher_terms_hold` before any
network request, including when a journal already contains a feed.
Reuse restrictions and uncertain rights require separate review.

Of the 73 remaining routes, three already have [one-time results](spec141-government-news-20261229.md#reconciliation-with-the-policy-route).
The other 70 require individual review. The 18 static refusals have no
live feed measurements. Together these make 88 unchecked routes with 264
unobserved slots. The three previously selected routes still account for
three observed pages and six missing slots. No new route was enabled.
