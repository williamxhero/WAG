# SearXNG 版本与中文引擎评估

[WAG #131](https://github.com/williamxhero/WAG/issues/131) · 更新于 2026-12-17

当前交付分支 `wag-production` 的固定基线仍为 `9fea41204fdfa7a5cfa15b0ebd12904c520478ce`。本文将 2026-12-05 的候选记录更新到 2026-12-16 发布的官方镜像。结论保持为不升级、不启用新引擎。本文是来源、配置和运行时身份评估，不是生产部署或真实出口验收。

## 上游候选

SearXNG 采用滚动发布。2026-12-17 核对到的最新官方镜像构建于 2026-12-16。镜像标签 revision 与源码提交一致。[上游发布说明](https://docs.searxng.org/admin/update-searxng.html) · [官方镜像仓库](https://github.com/searxng/searxng/pkgs/container/searxng) · [源码提交](https://github.com/searxng/searxng/commit/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7)

| 可复验身份 | 2026-12-17 核对值 |
| --- | --- |
| 镜像标签 | `2026.12.16-8394d4f5b` |
| 上游源码 SHA | `8394d4f5bd83c6ef9487d03c2eace3f5b71047f7` |
| 镜像索引 SHA-256 | `dd79ab04f65f3a68b5fcf5530b6fb51958b2e1e965c9e771318571e600fcd5f2` |
| Linux amd64 镜像 SHA-256 | `34569dc5ef686eefd4c3c03f3475028c54c2207c435f56f60d37f734f26bda62` |
| 镜像创建时间 | `2026-12-16T15:23:11Z` |
| 容器 Python / ABI | `3.14.8` / `cpython-314-x86_64-linux-gnu` |

与固定基线比较，上游候选前进 269 个提交。`requirements.txt`、`searx/network/client.py`、`searx/network/network.py` 均有改动；百度、搜狗、搜狗微信、360 搜索、Quark、ChinaSo 以及 Bing、Yandex 等模块也有变更。最新随包 `settings.yml` 中百度、搜狗、搜狗微信、360 网页/视频、Quark 和 ChinaSo news 配置均为停用，其中 ChinaSo news 另标记为 inactive。此前基于 `e734a72f` 的引擎源码行为和时间范围能力结论不自动适用于这个新提交，尚需针对新提交逐模块复核。上游差异见[比较页](https://github.com/searxng/searxng/compare/9fea41204fdfa7a5cfa15b0ebd12904c520478ce...8394d4f5bd83c6ef9487d03c2eace3f5b71047f7)。WAG 下游 A 候选的安装和工件收据绑定旧源码与 Python 3.12，不能沿用来批准新镜像或替换后的模块。[A 工件对账 #164](https://github.com/williamxhero/WAG/issues/164)

本地隔离容器使用精确 amd64 摘要和 `--network none` 直接调用镜像虚拟环境解释器读取版本与 ABI。此项仅确认解释器身份，没有运行搜索或做引擎出口测试。用镜像默认入口尝试传入 `python --version` 时，入口脚本仍启动了服务并尝试写入只读层，之后因断网无法加载远端数据；该次尝试已停止，不作为镜像启动成功或失败的结论。后续完整启动验证需要单独提供适配只读约束的临时配置、联系人字段和数据缓存。

## 中文适配器

以下状态表保留 2026-12-05 对 `e734a72f` 候选的模块分析，不能视为 2026-12-16 候选的逐模块验收。2026-12-16 候选配置仍默认停用上述中文引擎。新提交中的源码行为、时间范围解析、真实可用性、响应和验证消耗尚未测。

| 候选 | 源码观察 | 评估结论 |
| --- | --- | --- |
| 百度网页 | 模块两版均存在，默认停用；新版源码对象已变动，声明支持时间范围。 | 保留候选。与 #134 的百度官方 API 是不同入口，原生模块结果仍需页面日期证据。 |
| 搜狗网页 | 模块两版均存在，默认停用；新版源码对象已变动，声明支持时间范围。 | 保留候选，须独立核验解析结果、出口和日期证据。 |
| 搜狗微信 | 独立 news 模块，两版均默认停用；新版模块有变动，未声明支持时间范围。 | 留作评估候选，#82 的公众号主路径继续使用已定义的官方 Provider 契约。 |
| 360 搜索 | 两版均包含网页和视频模块，两者默认停用。新版网页模块已变动，声明支持时间范围，随包配置的超时为 20 秒。 | 网页版可列为 general 候选；视频入口单独评估。实际 P95 和解析成功率待验证。 |
| Quark / ChinaSo news | 两版均默认停用；ChinaSo news 还带 inactive 标记。两者模块对象均有变化。 | 继续按下游已约定的受保护身份验收。Quark 的 operator hold 仍适用。 |

旧版表格来源为[2026-12-05 候选配置](https://github.com/searxng/searxng/blob/e734a72f5e87de5ab424006fb40b745c93dc9bbe/searx/settings.yml)和[模块目录](https://github.com/searxng/searxng/tree/e734a72f5e87de5ab424006fb40b745c93dc9bbe/searx/engines)。当前镜像对应的[配置](https://github.com/searxng/searxng/blob/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7/searx/settings.yml)已复核默认启用状态，逐模块源码能力复核仍未完成。

## 升级验收

保留当前固定基线。最新版使用 Python 3.14，与当前 A 工件的 Python 3.12 ABI 不同，不能复用原安装验收。升级前仍需审阅上游差异对原生解析、保护挂载、模块 provenance、运行依赖及 ABI 的影响，并由 A 交付流程固定新目标工件、锁定依赖及核验运行准入。新引擎需有已批准的 capability、明确的路由与样本上限，再按 [#128](https://github.com/williamxhero/WAG/issues/128) 的对照口径记录成功率、验证码率、P95 和日期证据。当前完成的是镜像身份、运行时 ABI、候选差异规模和默认启用状态刷新；逐模块源码审阅、升级、引擎启用与真实出口复测仍待执行。
