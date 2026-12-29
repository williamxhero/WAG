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
