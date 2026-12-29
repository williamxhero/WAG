# Government news route review, 2026-12-29

## Purpose and access

The owner requested a first diagnostic pass with separate source reviews.
These two decisions cover public availability and date extraction in a
private, short-lived process. The [site statement](https://www.gov.cn/home/2014-02/23/content_5046258.htm)
limits commercial republication in the original form, prohibits distortion
and requires authorization for websites or media to repost material
provided by third parties. Neither route has permission to publish a feed,
aggregate content for redistribution or ingest an article archive. The
statement does not expressly authorize automated access. No site
authorization is claimed.

For this purpose the process reads ordinary public pages, examines the
generated XML locally and discards all content after the check. It exposes
no article or feed to another user. The operator keeps only private request,
hash and date evidence. No HTML, headline list, article excerpts or feed
XML are retained. Neither the earlier policy document decision nor
government disclosure obligations are used to authorize news reuse.
Both candidates remain disabled for subscriptions and indexing.

## Route and impact review

The [pinned handler review](spec82-rsshub-gov-cn-news-branch-policy-followup-20261229.md)
identifies separate HTTPS resources. The [saved wildcard rules](spec82-rsshub-robots-review-20261228.json)
exclude none of these indexes, the statement, or the permitted detail
paths. Direct reads are limited to `www.gov.cn`. The two policy digests
in the [original review](spec141-government-coverage-20261229.md#access-and-impact)
must match again on each selection before discovery.

| Candidate | Exact index on the reviewed host | Decision for this diagnostic |
| --- | --- | --- |
| `/gov/cn/news/bm` | `/lianbo/YAOWENLIEBIAO.json` | One serial check of the public joint bulletin. Agency and local releases may have different owners. Keep only metadata. |
| `/gov/cn/news/yw` | `/yaowen/liebiao/YAOWENLIEBIAO.json` | One serial check of the news listing. Third-party news may appear. Do not copy the generated feed outside the process or follow external links. |

The project assessment under [article 18](https://www.gov.cn/zhengce/content/202409/content_6977766.htm)
limits the load to the same first 20 items used by the public listing.
The host sees at most six requests in a rolling minute and no parallel
connections from this check. Up to 23 HTTPS responses per route can use
at most 23 MiB of body data, including both policy reads. No browser
assets, login, cookies, proxies, credentials, redirects or retries are
used. The application runs offline with an empty cache. The
[reader](../scripts/spec82_rsshub_government.py) checks all selected
links before it reads any article. Only numbered monthly articles under
`/lianbo/bumen/`, `/lianbo/difang/` and `/yaowen/liebiao/` qualify.
A malformed list, unknown path, duplicate or prior article ends that
selection. Stop both checks on a publisher refusal, challenge or policy
change. Keep a full minute between independent checks and bind any
previous article URL hashes to the second selection.

The [operator procedure](spec82-subscription-probe.md#isolated-government-news-checks)
keeps the real RSSHub order and samples only three pages per route.
Unknown-zone clocks, missing dates and failures stay visible in the
results. A passing fixture cannot establish publisher availability,
page accuracy or a right to redistribute material.

## Offline evidence

With the pinned image and no external network, each branch received 24
synthetic index entries. Both returned HTTP 200 with 20 ordered articles
and publication fields. Each used 23 fixture reads including the two
policy checks. The first three pages were reused for the WAG sample.
A separate real-time pacing experiment for the news listing finished in
181.88 seconds. No seventh read fell within 60 seconds of the first in
any rolling group of seven. The TLS tests verify the same budgets, reject
a reordered or shortened feed and confirm a byte-identical journal on
resume. The overlap test places a previously read URL at position 20
and observes zero article reads.
