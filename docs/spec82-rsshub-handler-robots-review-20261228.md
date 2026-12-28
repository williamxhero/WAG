# RSSHub literal handler-host robots review — 2026-12-28

This report records one low-rate HTTPS `GET /robots.txt` for each of the 60 literal publisher or upstream hosts in the bound 71-host handler queue. Nine dynamic or placeholder strings and two RSSHub documentation/service hosts were not queried. Redirects were not followed. No feed, article, RSSHub route, production service or shared proxy was contacted.

The observations are host-root evidence only. They have not been checked against the exact HTTP paths used by each RSSHub handler, and they do not establish content reuse or sampling permission. All 91 candidate routes remain disabled.

## Outcomes

| Outcome | Hosts |
| --- | ---:|
| HTTP error unresolved | 1 |
| Redirect not followed | 5 |
| HTTP 404, no permission inferred | 20 |
| HTTP 200 rules retrieved, route path not assessed | 32 |
| Transport error unresolved | 2 |

## Host observations

| Host | Status | Outcome | Associated routes |
| --- | ---: | --- | --- |
| `3g.163.com` | 301 | Redirect not followed | `/163/news/rank/whole/click/day` |
| `a.jiemian.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/jiemian/lists/65`, `/jiemian/lists/800`, `/jiemian/lists/801` |
| `api-one-wscn.awtmt.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/wallstreetcn/live`, `/wallstreetcn/news` |
| `api.bilibili.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/bilibili/hot-search`, `/bilibili/popular/all` |
| `api.factpaper.cn` | 404 | HTTP 404, no permission inferred | `/thepaper/factpaper` |
| `api.thepaper.cn` | 404 | HTTP 404, no permission inferred | `/thepaper/channel/119908`, `/thepaper/channel/25950`, `/thepaper/channel/25951` |
| `api.xueqiu.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/xueqiu/hots` |
| `c.m.163.com` | 404 | HTTP 404, no permission inferred | `/163/today` |
| `cache.thepaper.cn` | 404 | HTTP 404, no permission inferred | `/thepaper/sidebar` |
| `cdn.gelonghui.com` | 404 | HTTP 404, no permission inferred | `/gelonghui/live` |
| `datanews.caixin.com` | 302 | Redirect not followed | `/caixin/latest` |
| `disc.static.szse.cn` | 404 | HTTP 404, no permission inferred | `/szse/disclosure/listed/notice` |
| `district.ce.cn` | 301 | Redirect not followed | `/ce/district` |
| `fgk.chinatax.gov.cn` | 404 | HTTP 404, no permission inferred | `/gov/chinatax/latest` |
| `fm.caixin.com` | 302 | Redirect not followed | `/caixin/latest` |
| `gateway.caixin.com` | 404 | HTTP 404, no permission inferred | `/caixin/finance/regulation`, `/caixin/latest` |
| `gw.m.163.com` | 404 | HTTP 404, no permission inferred | `/163/today` |
| `img.ithome.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/ithome/it` |
| `k.caixin.com` | 404 | HTTP 404, no permission inferred | `/caixin/k` |
| `m.thepaper.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/thepaper/channel/119908`, `/thepaper/channel/25950`, `/thepaper/channel/25951`, `/thepaper/featured` |
| `m.toutiao.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/toutiao/channel/news_hot` |
| `mainssl.geekpark.net` | 200 | HTTP 200 rules retrieved, route path not assessed | `/geekpark` |
| `money.163.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/163/news/rank/whole/click/day` |
| `mp.weixin.qq.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/gov/nmpa/xxgk/ggtg` |
| `news.163.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/163/news/rank/whole/click/day` |
| `news.ifeng.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/ifeng/news` |
| `news.inewsweek.cn` | 404 | HTTP 404, no permission inferred | `/inewsweek/survey` |
| `news.sina.com.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/sina/rollnews` |
| `paper.people.com.cn` | 404 | HTTP 404, no permission inferred | `/people/paper` |
| `papi.jiemian.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/jiemian/lists/65`, `/jiemian/lists/800`, `/jiemian/lists/801` |
| `search.bilibili.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/bilibili/hot-search` |
| `sousuo.gov.cn` | unavailable | Transport error unresolved | `/gov/zhengce/wenjian` |
| `sousuo.www.gov.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/gov/cn/news/bm`, `/gov/cn/news/yw` |
| `sso.ifanr.com` | 404 | HTTP 404, no permission inferred | `/ifanr/digest` |
| `static.21jingji.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/21caijing/channel/热点` |
| `static.daily.zhihu.com` | unavailable | Transport error unresolved | `/zhihu/daily` |
| `static.wscn.net` | 404 | HTTP 404, no permission inferred | `/wallstreetcn/news` |
| `tv.cctv.com` | 404 | HTTP 404, no permission inferred | `/cctv/tv/lm/xwlb` |
| `video.caixin.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/caixin/latest` |
| `vp.fact.qq.com` | 404 | HTTP 404, no permission inferred | `/qq/fact` |
| `wp.m.163.com` | 404 | HTTP 404, no permission inferred | `/163/today` |
| `www.caixin.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/caixin/latest` |
| `www.cs.com.cn` | 404 | HTTP 404, no permission inferred | `/cs` |
| `www.factpaper.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/thepaper/factpaper` |
| `www.geekpark.net` | 200 | HTTP 200 rules retrieved, route path not assessed | `/geekpark` |
| `www.gelonghui.com` | 404 | HTTP 404, no permission inferred | `/gelonghui/live` |
| `www.guancha.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/guancha/headline` |
| `www.infoq.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/infoq/recommend` |
| `www.ithome.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/ithome/ranking/24h` |
| `www.jiemian.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/jiemian/lists/65`, `/jiemian/lists/800`, `/jiemian/lists/801` |
| `www.ndrc.gov.cn` | 403 | HTTP error unresolved | `/gov/ndrc/xwdt` |
| `www.news.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/news/xhsxw` |
| `www.nytimes.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/nytimes/daily_briefing_chinese` |
| `www.pbc.gov.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/gov/pbc/goutongjiaoliu` |
| `www.pingwest.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/pingwest/status` |
| `www.qbitai.com` | 200 | HTTP 200 rules retrieved, route path not assessed | `/qbitai/category/资讯` |
| `www.stcn.com` | 404 | HTTP 404, no permission inferred | `/stcn/article/list/kx`, `/stcn/article/list/yw`, `/stcn/article/rank/yw` |
| `www.szse.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/szse/disclosure/listed/notice` |
| `www.thepaper.cn` | 200 | HTTP 200 rules retrieved, route path not assessed | `/thepaper/sidebar` |
| `xueqiu.com` | 301 | Redirect not followed | `/xueqiu/hots` |

Every host record retains the handler source, response byte count, robots body digest when present, parsed user-agent groups, and redirect location when returned. `404` means the file was not found and is not treated as permission. `403`, transport failures and redirects remain unresolved.

Evidence is bound to RSSHub source commit `acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6` and source-map SHA-256 `16cdaa2a128b5b98e64c6d8054aed8231c2b28841259118adb4bd423798228f3`.
