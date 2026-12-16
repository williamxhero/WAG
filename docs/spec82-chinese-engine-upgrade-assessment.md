# SearXNG 版本与中文引擎评估

[WAG #131](https://github.com/williamxhero/WAG/issues/131) · 2026-12-05

当前交付分支 `wag-production` 指向固定基线 `9fea41204fdfa7a5cfa15b0ebd12904c520478ce`。本次核对源码和已发布镜像。升级、引擎启用与真实出口复测仍待验收。

## 上游候选

SearXNG 采用滚动发布。2026-12-05 核对时，官方镜像仓库的 `latest` 对应版本 `2026.12.4-e734a72f5`，其 amd64 镜像标签中的完整源码提交与当时 upstream master 一致。后续评估应以固定提交和镜像摘要复验。[上游发布说明](https://docs.searxng.org/admin/update-searxng.html) · [官方镜像仓库](https://github.com/searxng/searxng/pkgs/container/searxng) · [源码提交](https://github.com/searxng/searxng/commit/e734a72f5e87de5ab424006fb40b745c93dc9bbe)

| 可复验身份 | 值 |
| --- | --- |
| 上游源码 SHA | `e734a72f5e87de5ab424006fb40b745c93dc9bbe` |
| 镜像索引 SHA-256 | `a20a461d9fc6b6ac3715291d8aa2b180ba0ce479a0663cbe068a5ee95e77f7b9` |
| Linux amd64 镜像 SHA-256 | `aec94a68730c42e7c9466490de4ebeb32c1285fda5047dcb50db8e8686d39eb5` |

上游候选比固定基线多 254 个提交。其 Bing、Yandex、Quark、ChinaSo 四个引擎模块的 Git 对象摘要均有变化。WAG 下游 A 候选已按固定模块和工件进行隔离安装校验，不能沿用该收据验收替换后的模块。[上游差异](https://github.com/searxng/searxng/compare/9fea41204fdfa7a5cfa15b0ebd12904c520478ce...e734a72f5e87de5ab424006fb40b745c93dc9bbe) · [A 工件对账 #164](https://github.com/williamxhero/WAG/issues/164)

## 中文适配器

以下状态来自上游候选源码中的随包配置，并与固定基线交叉核对。它们描述源码能力，真实可用性、响应和验证消耗仍未测。

| 候选 | 源码观察 | 评估结论 |
| --- | --- | --- |
| 百度网页 | 模块两版均存在，默认停用；新版源码对象已变动，声明支持时间范围。 | 保留候选。与 #134 的百度官方 API 是不同入口，原生模块结果仍需页面日期证据。 |
| 搜狗网页 | 模块两版均存在，默认停用；新版源码对象已变动，声明支持时间范围。 | 保留候选，须独立核验解析结果、出口和日期证据。 |
| 搜狗微信 | 独立 news 模块，两版均默认停用；新版模块有变动，未声明支持时间范围。 | 留作评估候选，#82 的公众号主路径继续使用已定义的官方 Provider 契约。 |
| 360 搜索 | 两版均包含网页和视频模块，两者默认停用。新版网页模块已变动，声明支持时间范围，随包配置的超时为 20 秒。 | 网页版可列为 general 候选；视频入口单独评估。实际 P95 和解析成功率待验证。 |
| Quark / ChinaSo news | 两版均默认停用；ChinaSo news 还带 inactive 标记。两者模块对象均有变化。 | 继续按下游已约定的受保护身份验收。Quark 的 operator hold 仍适用。 |

来源为上游固定提交的[默认配置](https://github.com/searxng/searxng/blob/e734a72f5e87de5ab424006fb40b745c93dc9bbe/searx/settings.yml)和[引擎模块目录](https://github.com/searxng/searxng/tree/e734a72f5e87de5ab424006fb40b745c93dc9bbe/searx/engines)。

## 升级验收

保留当前固定基线，先审阅上游差异对原生解析、保护挂载、模块 provenance、运行依赖及 ABI 的影响。需要升级时，由现有 A 交付流程固定目标工件并核验运行准入。新引擎需有已批准的 capability、明确的路由与样本上限，再按 [#128](https://github.com/williamxhero/WAG/issues/128) 的对照口径记录成功率、验证码率、P95 和日期证据。当前验收状态为源码评估已完成，升级与实测待执行。
