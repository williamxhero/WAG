# 澎湃新闻来源许可复核补记 — 2026-12-28

## 范围

固定 RSSHub 来源映射列出 6 个 `thepaper.cn` 候选路由。此次只追查主页中“法律声明”的入口，不请求 RSSHub 路由、feed 或文章页面。

## 观察

- 主页 `https://www.thepaper.cn/` 返回 HTTP 200，页脚出现“法律声明”，但该锚点没有 `href`。
- 主页加载的 Next.js 页面脚本将声明页路由映射为 `/statement`。
- `https://www.thepaper.cn/statement` 返回 HTTP 200 和 10,355 字节 HTML。该内容是应用页面壳，未包含声明正文。响应 SHA-256 为 `a92887dc1eb63806394df93f1dfd2c574e62c129f4659ff1b6a84f2af97a1980`。
- 同站脚本显示声明正文由 `/html/staticres/get?url=statement` 加载。直接请求该数据接口并禁用重定向时，服务器返回 HTTP 302，目标为站点首页。未跟随这次重定向。

最初确认页面脚本调用的数据接口时，有一次 GET 自动跟随了服务器重定向并返回首页 HTML。该响应已丢弃，没有用作声明或许可证据。未请求文章或订阅内容。

## 决定

未取得法律声明正文，无法据此确认 RSSHub 聚合、全文展示或事实核查路由的使用许可。6 个候选路由继续禁用，等待可核验的声明正文或明确授权。机器可读观察见[证据 JSON](spec82-rsshub-terms-review-thepaper-followup-20261228.json)。
