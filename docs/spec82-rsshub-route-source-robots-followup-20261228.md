# RSSHub handler source-path robots follow-up — 2026-12-28

## Scope

This follow-up corrects the earlier namespace-host attribution for thirteen candidate routes. The exact handler files were read from RSSHub commit `acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6`. One read-only `robots.txt` request was made per actual request host. Redirects were not followed. The [machine-readable evidence](spec82-rsshub-route-source-robots-followup-20261228.json) binds the handler source hashes, source paths, response digests, and path decisions.

## Findings

| RSSHub route | Actual handler source reference | Robots observation | Decision |
| --- | --- | --- | --- |
| `/weibo/search/hot` | The handler sends a request to `m.weibo.cn/api/container/getIndex` and references `s.weibo.com/top/summary`. | `m.weibo.cn` disallows `/`. `s.weibo.com/robots.txt` redirected to a different URL and was not followed. | Keep disabled. A referenced source host explicitly disallows the request path, and the other host is unresolved. |
| `/baidu/top` | `top.baidu.com/board` | `top.baidu.com/robots.txt` returned 404. | Keep disabled. A missing robots file does not grant permission. |
| `/zhihu/hot` | `api.zhihu.com/topstory/hot-lists/total` | The actual API path is disallowed by the returned robots rules. | Keep disabled. |
| `/zhihu/daily` | `daily.zhihu.com/api/4/stories/latest` and `daily.zhihu.com/api/4/story/:id` | Both paths are disallowed by the returned robots rules. | Keep disabled. |
| `/eeo/kuaixun` | `app.eeo.com.cn/kuaixun/` | The actual API host returns wildcard `Disallow: /`. | Keep disabled. |
| `/chinanews` | `www.chinanews.com.cn/` and same-host article links | Robots permits the observed root path. The terms review still withholds admission without written authorization. | Keep disabled. |
| `/sspai/index` | `sspai.com/api/v1/article/index/page/get` and article API paths | The observed API prefix is not disallowed by robots. The user agreement prohibits automated access without written consent. | Keep disabled. |
| `/infzm/hot` | `www.infzm.com/hot_contents` | The returned robots file has an empty `Disallow` value. The candidate terms page was inconclusive. | Keep disabled. |
| `/gov/zhengce/zuixin` | `www.gov.cn/zhengce/zuixin.htm` and `www.gov.cn/` | No matching disallow was observed for the listed paths. The site statement does not establish aggregation permission. | Keep disabled. |
| `/bilibili/hot-search` | `api.bilibili.com/x/web-interface/wbi/search/square` | The host robots file says `User-agent: *` and `Disallow: /`. The handler's actual API request path is disallowed. | Keep disabled. |
| `/bilibili/popular/all` | `api.bilibili.com/x/web-interface/popular` | The host robots file says `User-agent: *` and `Disallow: /`. The handler's actual API request path is disallowed. | Keep disabled. |
| `/xueqiu/hots` | `api.xueqiu.com/statuses/hots.json` | The host robots file says `User-agent: *` and `Disallow: /`. The handler's actual API request path is disallowed. | Keep disabled. |
| `/gov/pbc/goutongjiaoliu` | `www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html` | The robots file allows `Baiduspider` but gives `User-agent: *` a `Disallow: /` rule. The review client is covered by the wildcard group, so the handler's actual path is disallowed. | Keep disabled. |

These path checks apply to the listed handler references only. They do not infer a terms license, test a feed, or authorize any request beyond the single robots lookup. All thirteen candidate routes remain disabled.
