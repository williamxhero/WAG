# RSSHub publisher terms review — 2026-12-28

## Scope

This is a limited review of ten publisher terms or copyright pages. Seven additional same-host pages were fetched after the original three-page review. Each page received one read-only HTTPS GET. Redirects were not followed. The [homepage-link candidate file](spec82-rsshub-terms-link-candidates-20261228.json) retains status, response digest, and links matching broad legal-page keywords. A matching link is only a lead. It does not establish permission.

The ten publisher terms pages were reviewed on their publisher hosts. Their response bodies are not stored. The [machine-readable review](spec82-rsshub-terms-review-20261228.json) records page digests and concise findings. No article, feed, RSSHub route, production service, or shared proxy was contacted.

## Findings

| Publisher | Candidate routes | Page | Finding | Decision |
| --- | --- | --- | --- | --- |
| 少数派 (`sspai.com`) | `/sspai/index` | [User agreement](https://sspai.com/page/agreement) | The agreement prohibits access with automated robots, crawlers, data-mining tools, or similar tools. It also requires written consent for use of protected service content. | Do not sample or admit without written permission. |
| 新京报 (`www.bjnews.com.cn`) | `/bjnews/cat/depth` | [Copyright notice](https://www.bjnews.com.cn/site/copyright) | The notice requires written authorization for commercial use and restricts copying, redistribution, display, and other reuse without written authorization. | Permission for this aggregation use is not established. Keep disabled. |
| 证券时报 (`stcn.com`) | `/stcn/article/list/yw`, `/stcn/article/list/kx`, `/stcn/article/rank/yw` | [Copyright notice](https://stcn.com/public/copyright.html) | The notice prohibits unauthorized crawling, caching, copying, redistribution, display, and related use of original content. | Do not sample or admit without written permission. |
| 中国政府网 (`www.gov.cn`) | five `/gov/...` routes | [Site statement](https://www.gov.cn/home/2014-02/23/content_5046258.htm) | The statement restricts commercial verbatim republication and says media or internet sites must obtain authorization before reposting content or services supplied by other units. | Permission for RSSHub collection and display is not established. Keep disabled pending rights-holder authorization. |
| 中国新闻网 (`www.chinanews.com.cn`) | `/chinanews` | [Legal statement](https://www.chinanews.com.cn/common/footer/law.shtml) | The statement says specified China News Service and China News Network content may not be reproduced, linked, reposted, or otherwise used by media, websites, or individuals without written authorization. Authorized media must use its contribution service. | No written authorization is present. Do not sample or admit. |
| 经济观察网 (`www.eeo.com.cn`) | `/eeo/kuaixun` | [Copyright notice](https://www.eeo.com.cn/aboutus/banquan.html) | The notice requires written special authorization for commercial, profit, or advertising use and restricts reproduction, copying, alteration, display, or use of content or service without written authorization. | No applicable written authorization is present. Keep disabled. |
| 南方周末 (`www.infzm.com`) | `/infzm/hot` | [Candidate terms URL](https://www.infzm.com/terms) | The URL returned HTTP 200 with a page titled “更多频道 | 南方周末”. It did not expose an identifiable terms or copyright statement in the reviewed response. | Permission remains unestablished. Keep disabled and locate the actual terms page before any sampling. |
| 环球网 (`huanqiu.com`) | `/huanqiu/news/china` | [Service terms](https://corp.huanqiu.com/terms/) | The terms say site content is protected and may be used only under authorization from 环球网 and relevant rights holders. They prohibit unauthorized copying, publishing, reposting, adaptation, compilation or commercial use. | No authorization is present. Keep disabled. |
| 国家统计局 (`www.stats.gov.cn`) | `/gov/stats/sj/zxfb` | [Service terms](https://www.stats.gov.cn/wzgl/202302/t20230217_1912857.html) | The statement permits reasonable, good-faith quotation of public news or reference information with attribution, but excludes third-party or restricted content and imposes conditions on reuse. | Whether the proposed feed aggregation satisfies those conditions is unverified. Keep disabled pending owner review. |
| 国家药品监督管理局 (`www.nmpa.gov.cn`) | `/gov/nmpa/xxgk/ggtg` | [Site usage guide](https://www.nmpa.gov.cn/hudong/wzhshyzhn/index.html) | The page is a site usage guide and copyright footer. It does not provide a clear content-aggregation license in the reviewed response. | Permission remains unestablished. Keep disabled. |

Other homepage matches did not establish publisher permission. Some lead to a different corporate host whose robots policy was not reviewed. A privacy policy is not a content license. A homepage link containing a legal keyword is not treated as a grant. No positive permission was inferred from silence, a missing robots file, an inconclusive page, or a redirect.

## Outcome

All 91 candidate routes remain disabled. The reviewed pages provide reasons to withhold several sources pending explicit permission and leave other reviewed sources conditional or inconclusive. The remaining 52 publisher hosts still need terms review, and route-level robots matching must use each pinned handler's actual request paths. This report does not authorize sampling and does not complete #141.
