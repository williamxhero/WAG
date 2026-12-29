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

## First live observation

The target ran the [reviewed revision](https://github.com/williamxhero/WAG/commit/ea1438b454e95c74bbaae2ceafa83786bac60b79)
once at `2026-12-29T04:22:38.000Z` after [WAG CI](https://github.com/williamxhero/WAG/actions/runs/52446072820)
and [offline RSSHub CI](https://github.com/williamxhero/WAG/actions/runs/52446072620)
passed. Docker 29.1.3 reported Linux amd64 image
`sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa`.
Both offline handler fixtures passed on that host before the live check.
The two policy checks matched the reviewed bytes. Seven serial publisher
reads and one container-local feed request all returned HTTP 200. The
seventh publisher read waited for the rolling minute limit. The run logged
eight attempts, eight requests, eight responses and zero stop events.
The container was removed and the isolated daemon stopped.

| Measurement | Observed |
| --- | ---: |
| RSS items with pubDate | 3/3 |
| Distinct article pages | 3/3 |
| E1 publication dates | 0/3 |
| E2 publication dates | 1/3 |
| Claimed from feed only | 2/3 |
| Unknown in rolling 24 hours | 1/3 |
| Verified in rolling 24 hours | 0/3 |

The one E2 label supplied a civil day. It could not establish a rolling
24-hour instant. The other two item dates only qualified as E4. Keep this
route disabled pending improved evidence and a separate scheduling review.
No HTML was retained. The results measure coverage only.

The read-only `aggregate` result matched the original report byte for byte.
The [first-pass reconciliation](spec82-subscription-probe.md#reconcile-the-first-sample-across-separate-approvals)
kept all 91 candidate routes and 273 article slots. One route had three
observations. The other 90 routes contributed 270 `feed_not_checked`
slots. This leaves the full-catalog check open.

| Private receipt or input | SHA-256 |
| --- | --- |
| Catalog | `1bda5ebcc2b219aab444d8c56d8adb41386e358e269a8381c54702f9c8adcc7b` |
| Source archive | `1bf49baa913e2bbe098a6384687d688452dc6c3f141d4346d13bbe6ef16fe572` |
| Offline fixture log | `ee69691d893d24cb2a929554c2473ae0ae1d3b1e6f56b19ae4b9e999e4fbf80b` |
| Coverage policy | `644cb4a57965e2bf7836e76d372741223cb64528a92b95dc29b54896db31fca4` |
| Preview | `9ce6856bb9065728ce3745db7ad667c8b9ce1836a61b3c51485a55debd9228f1` |
| Selection | `ea6f3ea145210d24927698c0e3d55c0f40b226f2191ba0adb2627a6d6a26a6bc` |
| Journal, 32 records | `e23066b4ad431224f4010837978fa25b3f5e52d9b1e5fc257635b70a6f7cbc19` |
| Final journal chain head | `ad61d6eea7e79114abb0de2c5dad81cb45d3b6fec257d66081943a8ef73d423a` |
| Run and aggregate reports | `f6399f54f97007b0e4201909ac419073e24bf59cfdefbe1352ff005a446119c5` |
| First-pass report | `f9d80f2e0faf6dbdb255f054ae42c2bab3ed281ee9a5722d2cf92214d430a5d4` |
