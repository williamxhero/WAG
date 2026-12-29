# Government policy feed coverage review, 2026-12-29

This decision covers one private date and availability check of the latest
policy route, `/gov/zhengce/zuixin`. It does not approve a schedule, a public
feed, publication of article text, indexing or the other 90 candidates.
The project owner authorized individually reviewed sampling. No permission
from the site operator to republish or aggregate third-party material is claimed.

## Access and impact

The [site statement](https://www.gov.cn/home/2014-02/23/content_5046258.htm)
restricts commercial republication in the original form, distortion and
reposting material supplied by other organizations. This check reads
public pages and records only diagnostic metadata. The RSS representation
stays inside a disposable process and its private pipe. There is no public
listener, subscription service, stored HTML, title corpus or forwarding of
supplied content. The statement contains no express grant of automated
access. The [earlier rights review](spec82-rsshub-terms-review-20261228.md)
continues to apply to aggregation and display.

The [government information disclosure regulation](https://www.gov.cn/zhengce/content/2019-04/15/content_5382991.htm),
articles 20 and 24, describes proactive disclosure of administrative
regulations, rules and normative documents and provides for lookup,
consultation and download on government portals. Article 18 of the
[network data security regulation](https://www.gov.cn/zhengce/content/202409/content_6977766.htm)
requires an impact assessment for automated access and prohibits intrusion
and interference. The project decision is limited to ordinary public
access for this check. Neither provision is a license to redistribute
content or to disregard publisher restrictions.

The [reviewed wildcard rules](spec82-rsshub-robots-review-20261228.json)
have no exclusion matching the statement, the actual index
`https://www.gov.cn/zhengce/zuixin/`, its restricted child directory and
JSON paths, or the two numbered policy article patterns allowed by the
[reader](../scripts/spec82_rsshub_government.py). The reader checks the
exact rules and statement again before discovery. Any byte change ends
this selection without an index request.

| Public reference | HTTP | Bytes | SHA-256 |
| --- | ---: | ---: | --- |
| robots.txt | 200 | 811 | `5291b88da747d0481465f4c92e13eb5dbc8dccb981bcb47ab7f2db66275bd375` |
| Site statement | 200 | 23495 | `35a655fb198ed41eb643c2c25ec6fbdd45943e637bba662dbcffea0b176733d4` |
| Government information disclosure regulation | 200 | 67395 | `43dfc00d8ddbf53a2b1ca66d55b9fabc2f5e482c7d80a2bceaf0f350f462e5f7` |
| Network data security regulation | 200 | 71724 | `0e5afcdfd4d18e04258a874d1a280a4e339c750068ca7e640e606b515143e40d` |

The [isolated transport](spec82-subscription-probe.md#one-isolated-government-policy-check)
limits the check to eight serial HTTPS GETs on one exact host including
two review requests, no more than six in a rolling minute. Total publisher
response bodies cannot exceed 8 MiB. No credentials, shared proxy, browser
resources, background refresh, redirects or automatic retries are involved.
Each request uses the WAG isolated probe user agent. Challenges, refusals,
path changes and incomplete reads end the attempt. A date hit describes
extraction coverage only. The independent accuracy and current-day search
gates require their own evidence.
