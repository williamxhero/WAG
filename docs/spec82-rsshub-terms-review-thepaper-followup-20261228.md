# 澎湃新闻来源许可复核补记 — 2026-12-28

## 范围

固定 RSSHub 来源映射列出 6 个 `thepaper.cn` 候选路由。本次仅核对站方法律声明及固定提交中的 handler 静态请求来源，不请求 RSSHub 路由、feed、文章页面或事实核查内容。

## 法律声明观察

- 主页 `https://www.thepaper.cn/` 返回 HTTP 200，页脚出现“法律声明”，锚点没有 `href`。
- `https://www.thepaper.cn/statement` 返回 HTTP 200 和 10,355 字节 HTML。响应 SHA-256 为 `a92887dc1eb63806394df93f1dfd2c574e62c129f4659ff1b6a84f2af97a1980`。它是应用页面壳，声明正文由 API 加载。
- 页面脚本指向 `https://api.thepaper.cn/html/staticres/get?url=statement`。该接口返回 HTTP 200 JSON，12,130 字节，`data.title` 为“法律声明”。连续请求的声明正文一致，但顶层 `time` 字段变化，因此整份响应哈希不稳定。2026-12-28 13:53:17.679405 UTC 采样的声明正文为 11,828 UTF-8 字节，SHA-256 为 `b470df21994d335756fb37e5c616d95bc0c3f752d199bfeabd8f55021a997568`。
- 声明要求取得明确书面授权，在授权范围内署名并标注来源，并说明版权费用要求。现有材料没有证明 WAG/RSSHub 已获此授权。

早先对错误主机 `www.thepaper.cn/html/staticres/get?url=statement` 的请求返回 302。该次请求没有跟随重定向。另一次早期自动跟随请求返回的首页内容已丢弃，未作为声明证据。正确 API 主机的后续 200 响应是本次审查使用的声明证据。

## 固定 handler 的来源范围

已按 RSSHub 固定提交 `acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6` 检查六个映射路由涉及的 handler。首页精选从 `m.thepaper.cn` 读取页面并由共享 `utils.ProcessItem` 处理项目。频道 handler 读取 `m.thepaper.cn` 页面及 `api.thepaper.cn/contentapi/nodeCont/getByChannelId`。侧边栏读取 `cache.thepaper.cn/contentapi/wwwIndex/rightSidebar`。这五条澎湃站内路由应由已取得的澎湃声明覆盖审查，但书面授权条件尚未满足。

`/thepaper/factpaper` 的 handler 则请求 `api.factpaper.cn` 列表和详情接口，并通过 `factpaper.cn` 链接展示核查内容。该来源主机与权利主体需独立确认，不能仅凭澎湃声明推定其许可。对 `https://www.factpaper.cn/` 只请求了一次首页，得到 HTTP 200、1,357 字节 HTML，没有 title 或法律链接，响应 SHA-256 为 `bb18890ad5c7942909ee7159a014b05f5b513e23ce2428f574b1678713e53953`。裸域 `https://factpaper.cn/` 的 TLS 连接失败，没有尝试绕过 TLS 或回退 HTTP。没有请求事实核查列表或详情 API。

## 决定

声明正文已取得，但它没有授予当前未获书面授权的通用采集或全文展示许可。五条澎湃站内路由继续禁用。`/thepaper/factpaper` 也继续禁用，等待对 `factpaper.cn` / `api.factpaper.cn` 的独立条款与权利主体审查。机器可读记录见[证据 JSON](spec82-rsshub-terms-review-thepaper-followup-20261228.json)。
