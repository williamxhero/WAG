# Department document library coverage review, 2026-12-29

## Decision and limits

This review covers one private availability and date check for
`/gov/zhengce/zhengceku/bmwj`. The [earlier handler review](spec82-rsshub-gov-zhengceku-bmwj-policy-followup-20261229.md)
continues to govern scheduled collection, aggregation and redistribution.
All three remain disabled. The project owner approved individually reviewed
sampling. The publisher has provided no express license for republication.

The [government information disclosure regulation](https://www.gov.cn/zhengce/content/2019-04/15/content_5382991.htm)
describes public consultation of administrative documents under articles
20 and 24. This directory lists departmental policy documents. A link may
lead to material supplied by another organization. The [site statement](https://www.gov.cn/home/2014-02/23/content_5046258.htm)
restricts reposting and commercial reproduction. Limit the check to reading
public pages for diagnostic metadata. Keep the generated feed, titles and
bodies in memory. Retain no HTML, searchable text, copies for publication
or subscription output. Keep the journal and individual URLs private.

The [wildcard rules](spec82-rsshub-robots-review-20261228.json) have no
exclusion for the statement, the directory `/zhengce/zhengceku/bmwj/` or
the numbered monthly policy paths below. The reader rechecks the two
[reviewed hashes](spec141-government-coverage-20261229.md#access-and-impact)
before discovery. Any change ends the check.

Under the [automated access impact review](https://www.gov.cn/zhengce/content/202409/content_6977766.htm)
in article 18, the host receives at most six serial HTTPS GETs, including
two review requests, with no more than 1 MiB per response. The reader uses
the isolated WAG user agent. It makes no requests for browser assets and
uses no credentials, login, cookies, proxy, redirection or retries. A
challenge, refusal or incomplete read ends further publisher access.

## Handler and selection

The pinned library handler uses the shared configuration reader. Its input
is `http://www.gov.cn/zhengce/zhengceku/bmwj/`. In the [isolated check](spec82-subscription-probe.md#isolated-department-document-library-check)
the only directory connection is to the identical HTTPS path. This tests
the adapted transport. It cannot establish that the unmodified HTTP route
would work. The handler, RSS serialization, item order and dates run in
the pinned networkless image. The separate search directory on
`sousuo.gov.cn` is outside the selection.

WAG allows only numbered `content_<digits>.htm` pages in a valid six-digit
year and month directory under `/zhengce/`, `/zhengce/content/` or
`/zhengce/zhengceku/`. It resolves constrained relative paths against the
directory and maps exact same-host HTTP links to HTTPS before checking
their digests. Only the first three items may be sampled. If any one
matches an earlier policy article, none is requested. The [two prior news
observations](spec141-government-news-20261229.md#live-selections) reached
no detail pages. The reader does not infer article dates or time zones
from the directory's civil-day labels.

## Offline evidence

The pinned image returned HTTP 200 and all eight items with publication
fields from a synthetic directory after two simulated policy checks and
one directory read. No article body was requested by the handler. The TLS
fixture verifies separate WAG article reads, a maximum of seven requests
including loopback, a refusal on the second detail, overlap at position
three, incompatible and malformed encodings, and resumption without new
connections. These observations do not establish live page coverage.

## Target observation

After [WAG CI](https://github.com/williamxhero/WAG/actions/runs/52485524035)
and [RSSHub CI](https://github.com/williamxhero/WAG/actions/runs/52485523998)
passed at [ab1f94fd7](https://github.com/williamxhero/WAG/commit/ab1f94fd710f20419a72b9cea5926369da0c7222),
the target made one selection at 09:09:04 UTC. All five offline fixtures
had passed there on Docker 29.1.3, Linux amd64, using the pinned image.
The three earlier article URL digests matched the policy journal and
the shared health database. The two news journals had no article
requests. No old journal contained a stop or unfinished request.

The two review hashes matched. All six publisher GETs and the local feed
request returned HTTP 200. All 20 feed items contained a publication date.
The first three links led to three distinct new pages. None supplied an
extracted publication field. Each received E4 from `feed.item.pubDate`.
E1 and E2 coverage were both 0/3, with no verified rolling-day match.
Keep the route disabled. No content was saved for relabeling. The private
container and daemon exited. The production release, ledger and service
status summaries were byte-identical across the check.

Read-only aggregation reproduced the report. For the full catalog, we
checked the hashes of all three first-pass reports and the chains of all
four journals. The catalog, route, clock, policy and selection digests
matched the corresponding private inputs. Each selected row matched its
individual report. Only one copy of each unchecked row contributes to
the denominator. The [original policy](spec141-government-coverage-20261229.md#first-live-observation)
and [news](spec141-government-news-20261229.md#live-selections) outcomes
remain unchanged.

| First pass across the frozen catalog | Routes | Article slots |
| --- | ---: | ---: |
| Successful feeds with three distinct pages each | 2 | 6 |
| Feed rejected by local admission | 2 | 6 |
| Unchecked, including 18 static refusals | 87 | 261 |
| Total | 91 | 273 |

There were 23 requests and 23 responses across the four runs. The six
distinct pages contributed zero E1 hits, one E2 hit and zero verified
rolling-day results. The other 69 unchecked routes still need individual
review. No scheduled feed was enabled.

| Private input or receipt | SHA-256 |
| --- | --- |
| Source archive | `18fcf03373a4936aaaffc8271dc15bbb15a46c33ce31490475d9642bbdedd0f8` |
| 24-file checksum manifest | `1595e24897ffee612c453af9e22c9253446c7b4c9c3b4ae814551f54028cd393` |
| Target fixture log | `bafa70cdbd679a016125e6cf671a08a4c69b1facf38c2f7adbe32cb1281cb87f` |
| Policy | `b30f75a99f13c5716ce25f3b7670d3661c3d7ca6a08d53fb2c1e805c3075e20f` |
| Preview | `0c80ad5451effd3da8b31758f75fc97c294a4667acc9df83f8b75108b3ee7d0e` |
| Selection | `1c03c172e157f2dc516a2febcd31273a978ba0ebceb7b208b3c47c71388fd9ed` |
| Journal, 29 records | `68911dbedcee1d7201dfb87bf31c655f2b44a3a5ac7231b119e30ae312183393` |
| Final journal chain head | `28bba940c4ead239c95a2a7d692b8bffc8ccad5388d6a0e06486b3c91f7491e6` |
| Run and aggregate reports | `3e9483dcc13583b0efe18163bad2a945205661ead75d14c6b357fe6fbe443a5f` |
| Library first-pass report | `b3689dbf1306055c7e5fcc3a9ed3a2017b65839d20c16d358fd8e923b2598e53` |
