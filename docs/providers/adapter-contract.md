# Provider adapter 接口与契约测试

适用于 [SPEC #82](https://github.com/williamxhero/WAG/issues/82) 和 [#133](https://github.com/williamxhero/WAG/issues/133)。接口实现在 [provider-adapters.mjs](../../gateway/provider-adapters.mjs)，结果与诊断规则在 [provider-contract.mjs](../../gateway/provider-contract.mjs)。

## 百度免费额度与阿里云 IQS

2026-12-17 复核的[百度搜索 API](https://cloud.baidu.com/doc/qianfan-api/s/Jmwbl4qxs)列出每月 1,500 次免费额度，按天发放。[接入指南](https://cloud.baidu.com/doc/qianfan/s/nmweljpt3)给出的日额度约为 50 次。WAG 采用 UTC 日 50 次和 UTC 月 1,500 次两道本地上限。发送前扣次数，失败保留预留。旧 SQLite 账本中单日 51 到 100 次的记录继续参与对账，当日不会追加百度预留。无需重置账本。

本地计数无法观察同一账号的其他使用者、平台发放时点或剩余额度。只有确认账号不会转为付费调用，才可启用百度并确认费率。无法确定时保持关闭。测试使用合成账本，不代表平台实际免费余额。

阿里云请求固定为 `CNLiteBasic`，不开启增强摘要。按[联网搜索计费说明](https://help.aliyun.com/zh/document_detail/2862023.html)每千次 8 元计算，每次预留 1 分覆盖目录价。保留每日 20 次及每月 500 分的限制。

## 腾讯云 SearchPro 版本与费用

2026-12-18 复核的 [SearchPro 响应契约](https://cloud.tencent.com/document/product/1806/121811) 使用 `general` 和 `flagship`。已确认 `documented-max` 费率的适配器也兼容既有 `lite`、`standard` 响应。版本来自返回值，调用时不指定服务档位。传输层和响应正文必须给出相同版本。未知档位、大小写变化和多余空格均拒绝，保留已预留金额。原先只接受 `lite` 的调用方继续只接受 `lite`。

官方成功响应把页面条目列在 `Response.Pages`，其类型为字符串数组，每个字符串再编码一个包含 `title`、`url`、`date`、`passage` 和可选扩展字段的 JSON 对象。适配器只消费用于结果契约的字段，忽略不参与规范化的扩展值。离线契约测试覆盖官方信封和页面编码形式，并以合成值避免把该测试当作线上响应证据。官方字段名与现有解析器一致；一次线上 canary 曾观察到缺失的 `Pages`，在无额外官方响应形态依据时不对未知字段作猜测兼容。

按[腾讯云计费概述](https://cloud.tencent.com/document/product/1806/121798)，通用版和旗舰版目录价分别为每千次 4 元和 26 元，按日结算。两者均由现行每次 3 分的发送前预留覆盖。路由仍限定公众号站点，保留每日 12 次、腾讯每月 500 分及全局每月 1000 分的上限。实际账户费率需在启用前确认。计费策略、账号权限和真实供给的验收各自独立。

## 有限真实 canary（2026-12-20）

百度执行 1 次、阿里执行 2 次真实 API canary，均受项目预算账本保护。百度和阿里 OneDay 查询“中国国家统计局官网”，阿里默认请求查询“中华人民共和国国家统计局官网”。三次请求由隔离 Node 22.23.2 进程运行；凭证从主机权限 `0600` 的固定密钥文件读取，没有打印凭证或保留原始响应正文。WAG 常驻服务保持 active/running，配置中三个 Provider 仍默认关闭；canary 只在独立子进程中临时启用对应 Provider。临时源码目录已清理。

| Provider | 请求与结果 | WAG 账本预留 | 账号页面观察 | 跟踪记录 |
| --- | --- | ---: | --- | --- |
| 百度千帆 | 百度搜索 API，`success`，10 条结果；E4 claimed 10、unknown 0 | ¥0 | 请求前每日赠送剩余 50/50。首次刷新时页面尚未加载完成，随后复核显示剩余 49/50，未开通付费。 | [#134](https://github.com/williamxhero/WAG/issues/134#issuecomment-7872164116) |
| 阿里云 IQS | `CNLiteBasic` / `search/unified`，`success`，10 条结果；E4 claimed 10、unknown 0 | ¥0.01 保守预留 | 子进程按公开目录价设置了费率确认开关。账单尚未显示 IQS 专属条目，账号实际费率和结算金额待核实。 | [#135](https://github.com/williamxhero/WAG/issues/135#issuecomment-7872197745) |

按 #135 的 `timeRange=OneDay` 验收又执行 1 次阿里请求，返回 `success`、5 条结果，E4 claimed 5、unknown 0，账本再预留 ¥0.01。该请求证明 OneDay 请求映射和真实响应路径，不能扩大为日期质量或长期供给结论。[OneDay 收据](https://github.com/williamxhero/WAG/issues/135#issuecomment-7872536869)

调用后的 2026-12 账本读回为百度 1 次 / ¥0，阿里 2 次 / ¥0.02，既有腾讯 1 次 / ¥0.03，全局累计预留 ¥0.05。预留额不是供应商实际账单。此证据只覆盖有限 API 连通性、OneDay 请求映射与解析路径；E4 结果仍需按页面证据流程核验，不代表日期精度、长期供给质量、月账单或 #128 SearXNG 出口对照通过。腾讯真实 canary 仍是 `Response.Pages` 阶段失败，不在本次重放。

## 调用接口

`createProviderAdapter({ name, transport, enabled, ...options })` 创建统一的适配器对象。仓库实现支持 `baidu`、`aliyun` 和 `tencent`，默认停用。

| 接口 | 契约 |
| --- | --- |
| `adapter.name` | Provider 标识。 |
| `adapter.enabled` | 配置显式启用且已提供 transport 时为真。 |
| `adapter.search(input)` | 异步返回规范化结果数组。空数组表示合法的零结果响应。停用、超时、认证、限流、响应格式等失败按现有错误分类抛出。 |
| `adapter.cacheIdentity(input)` | 返回 `{ key, ttlMs }`。键包含 Provider、站点限定、结果上限、规范化查询、模式和时间窗。 |
| 腾讯诊断 | `adapter.diagnostic` 和特定返回或错误上的诊断字段只包含允许的阶段、类型、计数及认证状态。 |

输入以 `{ query, mode, timeWindow }` 为主，旧调用者也可传查询字符串。查询先做 NFKC、去首尾空白并合并连续空白，规范化后最多 500 个 UTF-16 代码单元。模式为 `general`、`news` 或 `strict`，默认 `general`。内部适配器接受空时间窗及 `day`、`week`、`month`、`year`，公开搜索 API 的时间窗开放范围由网关契约决定。

结果字段为 `title`、绝对 HTTP(S) `url`、`snippet`、`source`、`claimed_date`、`provider` 和 `date_status`。有来源声明时日期状态为 `claimed`，缺失时为 `unknown`。需通过页面证据链才能得到 strict 的 `verified`。

## 传输、预算与缓存

公众号路由向腾讯发送 `Site=mp.weixin.qq.com`。配置了 `site` 的适配器先校验整批记录，再按解析后的 URL 主机名精确匹配，最后应用数量上限。来源文字、路径或查询参数中的站点名不参与匹配。诊断的 `page_count` 和 `parsed_page_count` 记录上游数量，`result_count` 记录实际返回数量。整批站外结果按成功空结果缓存，保留该次预算预留。站点匹配不提高日期证据等级。

适配器向 transport 传入 `{ endpoint, api, body, maxResponseBytes, signal }`，读取带整数 HTTP 状态和字符串正文的响应。[HTTP transport](../../gateway/provider-http-transport.mjs)负责认证、目标校验和收发边界。适配器负责 Provider 特定请求、响应结构、超时和规范化。单次测试可以注入离线 transport，无需网络或凭证。

付费路由由调用方通过[路由层](../../gateway/provider-routing.mjs)和[持久预算账本](../../gateway/provider-budget.mjs)先预留再发送。直接调用 `adapter.search()` 只执行适配器契约。请求失败或返回空结果的既有预留仍保留。缓存 TTL 为 strict day 1 小时、news 2 小时，其余 24 小时；复用搜索缓存时，页面证据仍按查询时间窗重判。

## 契约测试

运行现有测试入口。

```sh
node --test --test-concurrency=1 gateway/provider-contract.test.mjs gateway/provider-adapters.test.mjs gateway/provider-http-transport.test.mjs gateway/provider-routing.test.mjs
```

测试覆盖请求映射、规范化字段、缓存分区、超时取消、拒绝畸形或过大响应、诊断脱敏、预留后发送和故障分支。新增适配器应沿用同一输出契约与独立 transport 注入点，并分别覆盖成功、空结果、错误响应和凭证脱敏。线上认证、计费和供给质量在对应 Provider 票据中验收。
