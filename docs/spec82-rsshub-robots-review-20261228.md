# RSSHub robots.txt observation — 2026-12-28

## Scope

A read-only HTTPS request fetched `robots.txt` once for each of 62 publisher namespace hosts in the 91-route map. Redirects were not followed. This report records host-root responses and RSSHub-internal route references. It does not yet match those roots to the actual publisher URLs requested by each handler. No feed route, article page, publisher homepage, production service, or shared proxy was contacted for this robots observation.

The request user-agent was `WAG-Source-Review/0.1`. The complete status and directive projection, response byte count, SHA-256, and affected route list are in the [machine-readable report](spec82-rsshub-robots-review-20261228.json).

## Findings

14 hosts returned rules. Their policy has not been evaluated against actual publisher request paths. 10 returned 404, 24 redirected, 2 returned another HTTP error, and 9 could not be read. None of those outcomes grants permission.

3 publisher namespace hosts have a wildcard `Disallow: /` rule in the fetched response. The earlier mapping of these host-root findings to four RSSHub candidate routes was incorrect and has been withdrawn. Some RSSHub handlers request a different subdomain or API host, so no candidate route is classified as blocked until the handler's actual URL is checked.

- `weibo.com` affects `/weibo/search/hot`.
- `www.baidu.com` affects `/baidu/top`.
- `www.zhihu.com` affects `/zhihu/daily`, `/zhihu/hot`.

Terms and content-license review now covers ten hosts. The 少数派 agreement and 证券时报 copyright notice restrict automated access or reuse. 新京报 and 中国新闻网 require written authorization for relevant reuse. 经济观察网's copyright notice also requires written special authorization for commercial use and restricts reuse without written permission. 中国政府网's statement does not establish permission for RSSHub collection or display. The 南方周末 candidate terms URL returned a page titled “更多频道” rather than an identifiable terms statement. 环球网 permits use only under its authorization terms. The 国家统计局 statement allows reasonable public-information quotation subject to conditions that have not been verified for this aggregation. The 国家药监局 page is a site guide, not a content license. The other 52 hosts remain unreviewed. No positive permission has been established for any route, and all 91 routes remain disabled. Robots observations alone do not establish permission to use an RSSHub handler or retrieve publisher content. See the [dated terms review](spec82-rsshub-terms-review-20261228.md).
