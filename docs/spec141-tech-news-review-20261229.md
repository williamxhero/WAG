# Four source reviews and first-pass decisions, 2026-12-29

The [ten-request receipt](spec141-tech-news-review-20261229.json) covers
four robots files, four homepages, one rights statement and one category
page. The earlier [homepage review](spec141-publisher-review-20261229.md)
looked for site terms. This follow-up checked RSS declarations on the
publisher's actual host and the Xinhua copyright link. No feed, publisher
API or article was requested in these two review logs. The serial client
used normal certificate verification, no redirects, credentials, cookies
or proxy, a 1 MiB bound and the probe's six-request host and 30-request
global rolling minute limits. Homepages were checked only after matching
the earlier robots digests. No page bodies were saved.

## Decisions

- **PingWest.** The earlier homepage and about observations did not
  establish permission. This time the homepage returned HTTP 200 but
  the client detected a challenge. The host was stopped immediately.
  The status API and article URLs received no calls.
- **Xinhua.** The site links to a [copyright statement](https://www.news.cn/company/copyright.htm)
  restricting use of Xinhua works, with distinct treatment of third-party
  material and agency publications. The pinned news handler can include
  summaries and full article descriptions. No permission for this use
  was identified. Withhold route sampling pending written authorization.
- **QbitAI.** Its [category page](https://www.qbitai.com/category/%E8%B5%84%E8%AE%AF)
  advertises an RSS alternate for the same category. The lowercase
  hexadecimal escapes in the declared path and the uppercase escapes
  produced by RSSHub encode identical UTF-8 bytes. The site and comment
  feeds are separate. The page has a copyright notice. No republication,
  scheduling or content storage is approved by this finding.
- **IT Home.** The homepage links to a general RSS service at `/rss/`.
  The pinned candidate requests a ranking page at `/block/rank.html`.
  A link to the general service provides no permission for all ranked
  detail paths. Keep the route unchecked.

## Host scope

The current review also checked the earlier [NDRC](spec82-rsshub-handler-robots-review-20261228.json)
and [NMPA](spec82-rsshub-robots-review-20261228.json) HTTP 403 records
against the pinned handlers. Both handlers request their respective
stopped HTTPS hosts. The probe carries these two stops and the PingWest
challenge into subsequent first-pass decisions before dispatch. GeekPark's
`www.geekpark.net` homepage also returned 403 in the earlier review.
The host check covers that exact name. No inference is made about
`mainssl.geekpark.net`. The GeekPark route remains disabled.
No stopped host was retried to check these decisions.

The [offline preflight](spec82-subscription-probe.md#check-the-complete-catalog-offline)
now lists eight robots exclusions, six terms holds, three stopped entry
hosts, three proxy requirements, one unsupported category and one feed
redirect. These 22 candidates keep all 66 sample slots. The other 69
still require individual review before any new collection. Of these,
five have [earlier first-pass outcomes](spec141-cac-releases-20261229.md#reconciliation-across-four-revisions).
The 86 unchecked routes retain 258 slots. Static refusals add no live
credit. No subscription was enabled.
