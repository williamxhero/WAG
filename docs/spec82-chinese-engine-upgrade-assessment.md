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

以下是对 2026-12-16 候选固定源码的静态复核。它核对随包配置、请求代码和解析逻辑，不代表服务商当前可用性、响应质量或验证消耗已经实测。下表中的时间范围是 SearXNG 向上游传递的参数，提供方实际采用的时间语义仍需样本验证。

| 候选 | 固定源码观察 | 评估结论 |
| --- | --- | --- |
| [百度网页](https://github.com/searxng/searxng/blob/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7/searx/engines/baidu.py) | 网页模块声明支持 day/week/month/year，通过基于当前 Unix 时间的秒数构造时间上下界；通用搜索和图片查询走不同参数。解析结果可能带 `time` 日期字段，并识别验证码重定向。随包网页、图片及开发分类配置均停用。 | 仅保留为搜索候选。它不同于 #134 百度官方 API；需核实上游日期字段证据、验证码率、出口和查询参数效果。 |
| [搜狗网页](https://github.com/searxng/searxng/blob/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7/searx/engines/sogou.py) | 声明支持 day/week/month/year，通过 `s_from` 和 `tsn` 传递筛选。结果日期从 cite 文本中匹配年月日；可识别验证码。随包网页及图片、视频配置停用。 | 保留为通用网页候选。cite 日期精度和页面一致性需样本确认，时间范围与验证码行为须测。 |
| [搜狗微信](https://github.com/searxng/searxng/blob/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7/searx/engines/sogou_wechat.py) | 独立 news 模块，未声明时间范围支持。解析 `timeConvert(...)` 脚本中的 Unix 时间作为 `publishedDate`；随包配置停用。 | 可继续评估为发现入口。该解析值仍需与公众号页面发布日期核对；#82 主路径继续使用已定义的官方 Provider 契约。 |
| [360 网页](https://github.com/searxng/searxng/blob/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7/searx/engines/360search.py) | 声明支持 day/week/month/year，以 `adv_t` 传筛选；请求在缓存未命中时额外访问搜索页获取 cookie。源码明确记录非中国 IP 可能收到空响应。随包超时 20 秒且默认停用。 | 有额外请求和地域依赖，先测出口、空响应率、验证码与 P95，再考虑 general 路由。 |
| [360 视频](https://github.com/searxng/searxng/blob/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7/searx/engines/360search_videos.py) | 单独视频模块，不声明时间范围支持；解析结果含 `publish_time` 转换的发布日期。随包默认停用。 | 与网页入口分开评估。不能将日期字段推断为支持时间窗。 |
| [Quark](https://github.com/searxng/searxng/blob/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7/searx/engines/quark.py) | 通用类别声明 day/week/month/year 时间范围。源码说明短时间内约 9 次请求后可能触发 Alibaba X5SEC CAPTCHA，检测后暂停 900 秒。配置默认停用。 | 保持 operator hold，不因静态时间范围支持而启用。任何测试需明确授权的样本预算、路由和保护身份。 |
| [ChinaSo news](https://github.com/searxng/searxng/blob/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7/searx/engines/chinaso.py) | 声明 day/week/month/year 时间范围，传 `stime` 和 `etime=now`；news 配置默认停用并标为 inactive。模块文档警告返回链接不是真实目标 URL，存在隐私风险。 | 继续禁用。时间范围能力不足以抵消链接隐私问题，需先解决官方所列问题及下游准入。 |

当前镜像的随包[默认配置](https://github.com/searxng/searxng/blob/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7/searx/settings.yml)和上表所链的引擎源码均已固定到同一提交。

## 升级验收

保留当前固定基线。最新版使用 Python 3.14，与当前 A 工件的 Python 3.12 ABI 不同，不能复用原安装验收。虽然逐模块静态审阅已完成，升级前仍需审阅上游差异对原生解析、保护挂载、模块 provenance、运行依赖及 ABI 的影响，并由 A 交付流程固定新目标工件、锁定依赖及核验运行准入。新引擎需有已批准的 capability、明确的路由与样本上限，再按 [#128](https://github.com/williamxhero/WAG/issues/128) 的对照口径记录成功率、验证码率、P95 和日期证据。尚未执行升级、启用引擎或真实出口复测。
