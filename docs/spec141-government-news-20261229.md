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

## Live selections

Both one-time checks used WAG `48d55cd6115bdd59ce6ff7c5d8136e8218a0d265`
after [WAG CI](https://github.com/williamxhero/WAG/actions/runs/52459503105)
and [RSSHub CI](https://github.com/williamxhero/WAG/actions/runs/52459503176)
passed. The target used Docker 29.1.3 on Linux amd64 with Node 22.23.2
on the host. Before the checks, all four networkless fixtures returned
200 with 6, 8, 23 and 23 simulated reads. No container remained after
either check. The dedicated daemon stopped and production was unchanged.

| Measurement on December 29 UTC | News listing `yw` | Joint bulletin `bm` |
| --- | --- | --- |
| Observation clock | 06:08:56 | 06:11:04 |
| Publisher responses | 3 HTTP 200 | 3 HTTP 200 |
| Matched policy digests | 2/2 | 2/2 |
| Index response | HTTP 200 | HTTP 200 |
| Local feed outcome | `publisher_not_admitted` | `publisher_not_admitted` |
| Detail requests | 0 | 0 |
| Sample pages | 0/3 | 0/3 |
| Host stop events | 0 | 0 |

The two runs shared the existing health ledger. More than two minutes
elapsed between the last publisher request of the first selection and
the first publisher request of the second. There were no prior article
digests to include. Each run recorded four attempts, four requests and
four responses, including the local feed failure. Each diagnostic process
exited normally after recording that failure. Neither route produced a
feed. All six sample slots remain missing.

The admission error occurred after the index read and before the first
detail read. The retained metadata cannot distinguish a malformed,
duplicate or out-of-scope link from a handler request that differed
from the reviewed sequence. No link was removed to obtain a passing
sample. No request was repeated. The results provide no new page-date
labels for #142. Both routes remain disabled.

### Reconciliation with the policy route

For each selection, `aggregate` under its original code, selection and
clock reproduced the original report. The [policy route](spec141-government-coverage-20261229.md#first-live-observation)
kept its original first-pass report at `ea1438b45`. A separate
`first-pass` under `48d55cd61` combined only the two news selections.
The reconciliation checked both report hashes, identical catalog rows,
disjoint route keys, original selection digests, journal heads and clocks.
Each selected row matched its individual report. Unselected rows count
once across the two reports. Distinct final URLs were counted privately.

| Coverage across 91 routes | Routes | Slots |
| --- | ---: | ---: |
| Feed succeeded with three distinct pages | 1 | 3 |
| Feed failed local admission | 2 | 6 |
| Unchecked | 88 | 264 |
| Total | 91 | 273 |

The three observed policy pages still contribute zero E1, one E2 and
zero verified rolling-day results. No scheduled source has been enabled.

### Private receipt digests

| Input or output | SHA-256 |
| --- | --- |
| Source archive | `fc062edc7ea2b32ea4e3537b80374c78e95a791853095c92e0ca84697c46c9bf` |
| Staged checksum manifest | `9dbe595b06e97e93e7ca64fa4c762e33cb7ed2164a9d0ce271cecbd443d594b7` |
| Target fixture log | `41351901749b9928b55eefe56d370c087a9b92cc3bedda06c261b792ee55e933` |
| News first-pass report | `cd93007b8a0740072dd2d8c0a7374dcbd5190f7ada7b93ce9993fc17f790f5fd` |
| `yw` policy | `5511f2f21b596ae3e898bd2c9f67446a5a20fef389b857c0a903b474a52572bf` |
| `yw` preview | `ba2745ba22e37441fd5367d62230ab230a6dd3fe4627773d6a89773b29f9c5f0` |
| `yw` selection | `5712eaf8998a6d4bc1b78a0507124cc2e3d0c4e95ade1b77af5cdca5a4e0bed5` |
| `yw` index response | `b65d8222d11b146ed1ef9d512e28f306412c2df3b0b6b4b5c8afa63d76fe9789` |
| `yw` journal, 14 records | `47e3ea7396f95024c173a98c4dc1cadb489b728e4aab42f721198f423475e107` |
| `yw` chain head | `cbc3ad1c34a7450b5f092fd4c955f2bd9c7ba457b3cffacfc43fe65e67511ec6` |
| `yw` run and aggregate | `ac0d7e4f2889056283490faeb541dd6e193fad16b1ace40798b47925d81c615d` |
| `bm` policy | `914fb7c42ad7fcd43c208dc71fd5a2cb4e8cc7d81b3fc6a16b64766b6429e2c8` |
| `bm` preview | `ffb29e7f9bccf8e65253368dd3ec9f279e827f6b71e4880678ba63ea47b45384` |
| `bm` selection | `a6936b5097eec466591f1b933a9504b5dc9b9195e6ddaf287dca6656779cc2c1` |
| `bm` index response | `9ffbf7f8663fa7c154d7521f017f037c15174cad3695c13e78590bd6eb34f585` |
| `bm` journal, 14 records | `bc92f4d9b30bb850f8f99739a0157a246386086001ad932c886488a221279e4d` |
| `bm` chain head | `ad79e077f2720139a1e29bdf2005b650553f3d04df19e795bf15ae4ce22fa74b` |
| `bm` run and aggregate | `7a5d36fa1a7e1682eb7e0edf594b67d36eee2c324fc8ae0b73d1867e528dcd08` |
