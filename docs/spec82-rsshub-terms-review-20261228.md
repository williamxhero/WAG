# RSSHub publisher terms review — 2026-12-28

## Scope

This is a limited review of 24 publisher homepages whose recorded robots response did not disallow `/`, plus hosts that returned 404 for `robots.txt`. Each homepage received one read-only HTTPS GET. Redirects were not followed. The [homepage-link candidate file](spec82-rsshub-terms-link-candidates-20261228.json) retains status, response digest, and links matching broad legal-page keywords. A matching link is only a lead. It does not establish permission.

Three same-host copyright or user-agreement pages were then reviewed. Their response bodies are not stored. The [machine-readable review](spec82-rsshub-terms-review-20261228.json) records page digests and concise findings. No article, feed, RSSHub route, production service, or shared proxy was contacted.

## Findings

| Publisher | Candidate routes | Page | Finding | Decision |
| --- | --- | --- | --- | --- |
| 少数派 (`sspai.com`) | `/sspai/index` | [User agreement](https://sspai.com/page/agreement) | The agreement prohibits access with automated robots, crawlers, data-mining tools, or similar tools. It also requires written consent for use of protected service content. | Do not sample or admit without written permission. |
| 新京报 (`www.bjnews.com.cn`) | `/bjnews/cat/depth` | [Copyright notice](https://www.bjnews.com.cn/site/copyright) | The notice requires written authorization for commercial use and restricts copying, redistribution, display, and other reuse without written authorization. | Permission for this aggregation use is not established. Keep disabled. |
| 证券时报 (`stcn.com`) | `/stcn/article/list/yw`, `/stcn/article/list/kx`, `/stcn/article/rank/yw` | [Copyright notice](https://stcn.com/public/copyright.html) | The notice prohibits unauthorized crawling, caching, copying, redistribution, display, and related use of original content. | Do not sample or admit without written permission. |

Other homepage matches did not establish publisher permission. Some lead to a different corporate host whose robots policy was not reviewed. A privacy policy is not a content license. A homepage link containing a legal keyword is not treated as a grant. No positive permission was inferred from silence, a missing robots file, or a redirect.

## Outcome

All 91 candidate routes remain disabled. The three reviewed pages above provide reasons to withhold admission pending explicit permission. The remaining sources still need individual terms and route-path review. This report does not authorize sampling and does not complete #141.
