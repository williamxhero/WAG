# RSSHub robots.txt observation — 2026-12-28

## Scope

A read-only HTTPS request fetched `robots.txt` once for each of 62 unique publisher hosts mapped from the 91 candidate routes. Redirects were not followed. No feed route, article page, publisher homepage, production service, or shared proxy was contacted.

The request user-agent was `WAG-Source-Review/0.1`. The complete status and directive projection, response byte count, SHA-256, and affected route list are in the [machine-readable report](spec82-rsshub-robots-review-20261228.json).

## Findings

14 hosts returned rules that still need path-level review. 10 returned 404, 24 redirected, 2 returned another HTTP error, and 9 could not be read. None of those outcomes grants permission.

3 hosts have a wildcard `Disallow: /` rule in the fetched response.

- `weibo.com` affects `/weibo/search/hot`.
- `www.baidu.com` affects `/baidu/top`.
- `www.zhihu.com` affects `/zhihu/daily`, `/zhihu/hot`.

Terms of service and content-license review has not been completed. All routes remain disabled. Robots observations alone do not establish permission to use an RSSHub handler or retrieve publisher content.
