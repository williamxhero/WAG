# SearXNG 版本与中文引擎评估

[WAG #131](https://github.com/williamxhero/WAG/issues/131) · 更新于 2026-12-28

## 2026-12-28 保护分支与 WAG 跨仓验收

WAG reliability run [52205241532](https://github.com/williamxhero/WAG/actions/runs/52205241532) passed at exact WAG commit `2c9fa2dd4766c179295189ab55293f5d4946ba7e`. Its required claim-candidate job installed and validated fork head `df008bd7b7236f1e68ea1359674f8ac121e35a69` against the pinned Python 3.12 wheel, including native parser/proxy/ledger/MCP release and cross-UID migration receipts. The full gateway/provider-cost/bootstrap/overlay/crawler test job and both SPEC103 native jobs passed. Fork PR [#31](https://github.com/williamxhero/searxng-ex/pull/31) was marked ready after this exact-head evidence and merged to `wag-production` as `114fea7c5fefe8e16fd03862e1bdffe51be45857`.

This verifies source integration and an isolated installed candidate. It does not verify a target deployment or real search. The latest target read-only check still reports `core_ok=true` and `public_connectivity_ok=false`, with SearXNG search and egress both `evidence_unknown/not_checked`. Production activation, a protected live release check, Chinese-engine admission, and real quality evidence remain outstanding.

上游 `34c191342` 已合入[保护分支候选 2506e8e56](https://github.com/williamxhero/searxng-ex/pull/31)。下文的冲突记录描述合并前的状态。通用请求使用 curl_cffi，受保护请求保留 HTTPX。[分支集成检查](https://github.com/williamxhero/searxng-ex/actions/runs/52187776297) 的 7 项任务均通过，覆盖 Python 3.11 至 3.14 和固定提交的离线保护测试。

[首次跨仓测试](https://github.com/williamxhero/WAG/actions/runs/52188158050/job/161381330825) 发现，探针限制响应体大小后重新创建普通 HTTPX 响应，导致 Bing 和 Yandex 解析器无法调用 `html()`。WAG [c73a9c07c](https://github.com/williamxhero/WAG/commit/c73a9c07cf710830ca212519f15d102372adeda1) 改用已安装保护包提供的响应类型，同时兼容旧包。

[新旧安装验收](https://github.com/williamxhero/WAG/actions/runs/52188649669) 均通过。候选工件 `wag-spec103-claim-candidate` 中的 `native-evidence.json` 记录了 626 个已核验文件。隔离环境中的 MCP 发布检查调用后端 1 次，封存 2 条结果，回放新增事务为 0。`native-ledger-migration.json` 记录了跨用户迁移的 3 条旧记录，暂停状态和身份均保留。候选 wheel 的 SHA-256 为 `6bb4f6c8769d12128fb3ae394d7cfb891b28b7bfa63046a6fe922b9823e7f332`。

验收范围限于离线环境。上述结果不能证明公网出口、中文搜索质量或生产升级成功。生产版本和引擎准入保持不变，仍需核对部署工件、运行环境及受保护的真实查询回执。

## 2026-12-28 latest 复核

重新查询上游 GitHub 最新提交和 GHCR `latest`。上游最新源码仍为 `34c191342322802232b0769e07c3bf5c48e22a93`（2026-12-26，`add yioop`）；GHCR `latest` 的 Linux amd64 manifest 仍为 `sha256:2d5bd0f63c5be84fa0ee9aed4a6482078d1e0c3914c565e33cd788a4d87636e5`，与 12 月 27 日已核验的 `2026.12.26-34c191342` 候选一致。未发现更新的上游提交或镜像内容。

该复核没有重新拉取镜像或启动服务。现有精确 manifest 的隔离静态核验仍是前一节所列 receipt。补充核对固定源码的 `setup.py` 后，声明为 `python_requires >=3.10`，因此不能把官方镜像的 Python 3.14 ABI 直接表述为源码不支持 3.12。现有 Python 3.12 保护工件仍不能直接验证新源码：需合并下游保护改动、适配上游 transport/依赖变更、重锁并重建工件，再跑精确 ABI 和保护验收。生产升级和中文引擎准入仍未发生。

### 2026-12-28 local amd64 manifest refresh

Pulled the current `latest` Linux amd64 manifest by digest `sha256:2d5bd0f63c5be84fa0ee9aed4a6482078d1e0c3914c565e33cd788a4d87636e5`. OCI labels identify version `2026.12.26-34c191342`, revision `34c191342322802232b0769e07c3bf5c48e22a93`, and creation time `2026-12-26T12:41:59Z`. Copied only `searx/settings.yml` from a stopped container and verified SHA-256 `db07591d5cf375a9a7df7939b984bba7039ab7cb0ee06edb40d473c507adaf50`, matching the existing `receipt-34c191342.json`. No SearXNG process or service was started. This refresh confirms the previously recorded latest manifest and static default-engine receipt; it does not change deployment or live acceptance status.

### 2026-12-28 Python 3.12 source compatibility and protected merge preflight

在独立 bare object database 中将用户 fork `wag-production`（fork tip `3129c0f5965034145369dec3962cbd93e5ad9ccf`）与上游 `34c191342322802232b0769e07c3bf5c48e22a93` 做 Git merge-tree 预检。共同基线为 `9fea41204fdfa7a5cfa15b0ebd12904c520478ce`。结果是 7 个文件存在 17 处内容冲突，包含 `requirements.txt`、`searx/network/client.py`、`searx/network/network.py`、`searx/results.py`、`searx/settings_defaults.py`、`searx/utils.py` 和 `tests/unit/network/test_network.py`。上游已将通用网络客户端由 `httpx` 改为 `curl_cffi`，而受保护传输及当前锁仍直接依赖 `httpx`/`httpcore`。保护 dispatch、reservation、refusal、部分结果和 transport shutdown 都必须在移植时逐项保留。

该固定上游 `setup.py` 声明支持 Python `>=3.10`，所以 Python 3.12 是一个可评估的源码构建目标。它还不是兼容性验收：上游新依赖与原保护锁尚未整合，重建 wheel 的摘要、Python ABI、源码 provenance 和完整 native acceptance 均未验证。merge-tree 只生成临时分析树，未改动 fork、未提交或推送 fork 变更，也没有拉取/启动新镜像、触发生产操作或发送搜索请求。此前“Python 3.14 与 Python 3.12 ABI 不同”只描述官方镜像和当前工件身份，不应单独作为源码升级不可行的结论。

## 2026-12-27 官方候选复核

GHCR `latest` 与日期标签 `2026.12.26-34c191342` 指向同一镜像索引。上游 GitHub Releases 的 latest 接口返回 404，因此以官方 GHCR 日期标签和 OCI revision 记录当前候选。与上一评估提交 `9d6818d9a54aaea9a11f0f47c67cc3e2574aa02e` 相比，上游前进 3 个提交，改动涉及工作流、`searx/engines/tiger.py` 和 `searx/settings.yml`。新增的 yioop 通用引擎在随包配置中为 `disabled: true` 且 `inactive: true`。受检的 19 个中文及现有路由引擎条目仍全部默认禁用，仅 ChinaSo news 另为 inactive。

在断网、只读容器内运行 [verify.ps1](../reports/spec82-upstream-20261225/verify.ps1) 的 `-Tag 2026.12.26-34c191342` 核验。[回执](../reports/spec82-upstream-20261225/receipt-34c191342.json) 绑定 Linux amd64 manifest `sha256:2d5bd0f63c5be84fa0ee9aed4a6482078d1e0c3914c565e33cd788a4d87636e5` 和源码提交 `34c191342322802232b0769e07c3bf5c48e22a93`。362 个 Python 文件及 settings 与固定源码树匹配。镜像使用 Python 3.14.8 / `cpython-314-x86_64-linux-gnu`，现有保护工件依赖 Python 3.12。生产未升级，引擎准入未变。

## 2026-12-25 基线

上游固定基线为 `9fea41204fdfa7a5cfa15b0ebd12904c520478ce`。2026-12-25 核对时，用户 fork 的 [wag-production](https://github.com/williamxhero/searxng-ex/commit/2cb32065262d6dbbe32ac93ef7195842abcc8bb5) 在该基线上另有 109 个提交。随后 GHCR `latest` 更新为官方候选 `2026.12.25-06c57d66c`，完整源码提交为 `06c57d66c1d1255c68b5c35dccd4a11dd9c7e8fc`。原生保护工件仍绑定 Python 3.12，不能直接替换。本次未升级或改变引擎准入。

## 2026-12-21 最新镜像复核

本地只读查询 GHCR `latest` 后拉取精确 Linux amd64 镜像进行静态核对。OCI revision 与 version 标签一致；镜像配置标签创建时间为 `16:08:32Z`，amd64 manifest 注记创建时间为 `16:08:50Z`。容器未启动 SearXNG 服务，也未发送搜索请求。

| 可复验身份 | 2026-12-21 核对值 |
| --- | --- |
| 镜像标签 | `2026.12.20-7338ddb46` |
| 上游源码 SHA | `7338ddb4683a620c534c4803b7c29dc091949131` |
| Linux amd64 manifest SHA-256 | `f8722f426612075bfad6877757da0c2a86f8f2b3e63afa0908f9c63297914c96` |
| amd64 config SHA-256 | `e88fd12909f0dc627773ebc486c80afdad17e43dee52414b15241be9d9052c8d` |
| 配置标签 / amd64 manifest 创建时间 | `2026-12-20T16:08:32Z` / `2026-12-20T16:08:50Z` |
| 容器 Python / ABI | `3.14.8` / `cpython-314-x86_64-linux-gnu` |

相对下文 12 月 19 日构建的 `d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504`，上游 master 前进 2 个提交：新增 `parallelapi` 官方 API 引擎及其 inactive 配置，并修复 Keenable 结果中 description 缺失时的字段处理。`parallelapi` 需要 API key，随包配置为空且 inactive，不启用它，也不发起付费请求。百度、搜狗、搜狗微信、360 网页/视频、Quark 和 ChinaSo news 的源码相对 `d32e8c0b9` 未改变，配置仍停用，ChinaSo news 仍 inactive。该镜像更新不改变本报告对中文引擎的准入结论。

对固定基线的提交差为 277（前一候选为 275）。上一个候选已记录的 `network.py` debug 日志仍会打印抽取后的客户端 kwargs，可能包含自定义 `curl_options` 值。此次两个提交未改动该网络日志；任何升级或启用 debug 之前仍需确认不会记录秘密。此处没有确认现网正在泄露敏感值。

## 2026-12-25 已拉取镜像复核（12 月 23 日构建）

初次复核仅查询 GHCR `latest` 元数据。后续按下表的 Linux amd64 摘要拉取官方镜像，在禁网只读容器中通过镜像自带虚拟环境复核，未启动搜索服务。

实测 Python `3.14.8`，ABI 为 `cpython-314-x86_64-linux-gnu`。逐个计算 Git blob ID 后，`searx/` 下 362 个上游 Python 文件和 `settings.yml` 全部与固定源码树匹配。镜像另有构建生成的 `version_frozen.py`，其 Docker 标签与 OCI 标签一致。此范围未覆盖所有系统依赖或生产运行时。

在仓库根目录用 PowerShell 7 运行 [核对脚本](../reports/spec82-upstream-20261225/verify.ps1) 可复算[回执](../reports/spec82-upstream-20261225/receipt.json)。主机通过 GitHub CLI 读取固定源码树，通过 Docker 获取指定镜像。回执中 `inventory_sha256` 覆盖以相对路径为键、文件 SHA-256 为值的排序紧凑 JSON。生成的版本文件单独计摘要。19 个受检引擎配置均默认禁用，其中 ChinaSo news 另标记为 inactive。实际部署的 overlay 和持久准入状态须独立核对。

| 可复验身份 | 2026-12-25 核对值 |
| --- | --- |
| 镜像标签 | `2026.12.23-83df62b08` |
| 上游源码 SHA | `83df62b08fba75f8bc54de31e44a105291cbd125` |
| Linux amd64 manifest SHA-256 | `1fa5cf15cee68f62cfd89b1a778e16f9177a02e39d5fc7c7674a311b2377688d` |
| amd64 config SHA-256 | `a8264e0a0455cf162e0af7753a5dacc1c30037e52a5fd77f1c8a1ce526cb078e` |
| config 标签 / amd64 manifest 创建时间 | `2026-12-23T11:14:15Z` / `2026-12-23T11:14:34.619858295Z` |
| 基础镜像 digest | `sha256:557c207355e459c4517b80d94f5e40c672c3e5dc7ddcb7f9af3e8581c2d51a4e` |

相较 12 月 20 日候选 `7338ddb4683a620c534c4803b7c29dc091949131`，上游前进 6 个提交。差异包括移除危险的 remote `command` 引擎、修复 Seznam 和 weather、校验 SQLite engine cache 名称，以及调整 Exa API search type。该六提交区间未修改本报告评估的百度、搜狗/微信、360、Quark 和 ChinaSo 引擎源码。当前固定基线仍落后 283 个提交。

固定到新 revision 的官方 `searx/settings.yml` 静态核对显示，百度网页/图片/开发分类、搜狗网页/图片/视频/微信、360 网页/视频和 Quark 网页/图片均为 `disabled: true`；ChinaSo news 同时为 `disabled: true` 和 `inactive: true`。因此新镜像不改变中文引擎准入结论。没有执行搜索请求、真实出口采样或付费 API 请求，也没有升级生产。

### 12 月 25 日稍后 GHCR latest 元数据复核

Linux amd64 manifest 为 `sha256:bf34fbca1118392f2385bfb4cacb4f0e429521fc5497cf7eb211105abf047c1a`，config digest 为 `sha256:24f9434d3760f4bb154188be48eaad0a7e2a8460fbc45695ed43236fa65cf76e`。镜像标签写明 `2026.12.25-06c57d66c`，revision 为 `06c57d66c1d1255c68b5c35dccd4a11dd9c7e8fc`，amd64 manifest 创建于 `2026-12-25T07:44:44.533084583Z`。

GitHub compare 显示 `83df62b08fba75f8bc54de31e44a105291cbd125` 到该 revision 前进两个提交，只涉及 `requirements-dev.txt`、`requirements.txt` 和 `searx/botdetection/http_sec_fetch.py`。本报告评估的中文引擎源码与 `settings.yml` 均未变化。新 amd64 manifest 的 base digest `sha256:557c207355e459c4517b80d94f5e40c672c3e5dc7ddcb7f9af3e8581c2d51a4e` 与前次已检查镜像相同。使用同目录下的 `verify.ps1 -Tag 2026.12.25-06c57d66c` 在禁网、只读、无挂载容器中独立复核。[新版回执](../reports/spec82-upstream-20261225/receipt-06c57d66c.json) 确认 Python `3.14.8` 和 `cpython-314-x86_64-linux-gnu`，362 个 Python 文件及 settings 与源码一致，生成的版本标签匹配。19 个引擎条目均默认禁用，其中仅 ChinaSo news 同时标记 inactive。

这次更新没有改变生产版本或引擎准入。当前候选的保护工件和部署解释器仍绑定既有 Python 3.12 运行时。新镜像不能替代现有工件，也不构成升级或线上质量验收。

生产时间线更正见 [交接记录](HANDOFF.md)。先前 `runtime-15etar2n` 遇到锁忙，恢复编号 4 对应的交易被回滚；其后 `runtime-2ly9x62y` 使用编号 4 恢复并提交。2026-12-25 对当前发布 `runtime-g0mo4rjp` 的只读准入最初返回 `unfinished_attempt`。按既有授权停止 WAG/SearXNG 发送方后，原生 `terminated_sender` 恢复签发编号 6，确认终止 1 个未完成发送，随后只读准入返回 `available`。重启后的一条新 gateway 查询仍触发保护拒绝：Bing 为 `cooldown`，Yandex 记录一次连接、一次 HTTP 尝试和 `runtime_error`，批次写入停止标记且没有重试。当前核心 readiness 为正常，公网状态为 degraded。脱敏细节见 [2026-12-25 受保护恢复报告](../reports/spec103-recovery-20261225/README.md)。这些状态和路由结果不能证明完整真实质量或严格日期门槛。

## 上游候选

SearXNG 采用滚动发布。2026-12-20 通过 GHCR `latest` 解析到 2026-12-19 构建；OCI 标签 revision 与源码提交一致。[上游发布说明](https://docs.searxng.org/admin/update-searxng.html) · [官方镜像仓库](https://github.com/searxng/searxng/pkgs/container/searxng) · [源码提交](https://github.com/searxng/searxng/commit/d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504)

| 可复验身份 | 2026-12-20 核对值 |
| --- | --- |
| 镜像标签 | `2026.12.19-d32e8c0b9` |
| 上游源码 SHA | `d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504` |
| 镜像索引 SHA-256 | `fef6fc765bbf465797b1aa22373b0f034ed2b92943f39ded6d91ab6a7704b84d` |
| Linux amd64 manifest SHA-256 | `87082e8c8a1414c9a4443c942774209a8adc189885f328e0b90ae39841ea1bec` |
| amd64 config SHA-256 | `58ee2c50746cade4e5f7b902cd0250f2eabf61e1863866167e5b6aef452d6514` |
| 镜像创建时间 | `2026-12-19T15:39:10Z` |
| 容器 Python / ABI | `3.14.8` / `cpython-314-x86_64-linux-gnu` |

与固定基线比较，上游候选前进 275 个提交。与 [12 月 16 日候选相比](https://github.com/searxng/searxng/compare/8394d4f5bd83c6ef9487d03c2eace3f5b71047f7...d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504)，源码与镜像运行时相关差异包括：依赖锁将 `pyyaml` 从 6.0.4 更新至 6.0.5、`curl_cffi` 从 0.17.0 更新至 0.17.1；`settings.yml` 仅为 TubeArchivist 添加 Firefox impersonation；`xpath.py` 增加 `impersonate` 请求参数，`yahoo.py` 处理缺少摘要的结果。百度、搜狗、搜狗微信、360 搜索、Quark、ChinaSo 等本报告评估的引擎源码均未变化。

`network.py` 新增 `debug` 级日志，打印提取后的客户端 kwargs，其中包括任意 `curl_options` 值。若自定义引擎将授权头或其他敏感值放入该映射，启用 debug 时可能进入日志；当前镜像静态配置未显示这些候选引擎配置了 `curl_options`，未证明现网已有敏感值泄露。升级审查应先确认该日志可安全化。完整上游差异见[比较页](https://github.com/searxng/searxng/compare/9fea41204fdfa7a5cfa15b0ebd12904c520478ce...d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504)。

最新镜像中百度、搜狗、搜狗微信、360 网页/视频、Quark 和 ChinaSo news 均停用，ChinaSo news 另标记为 inactive。WAG 下游 A 候选的安装和工件收据绑定旧源码与 Python 3.12，不能沿用来批准新镜像或替换后的模块。[A 工件对账 #164](https://github.com/williamxhero/WAG/issues/164)

在本地 Docker 拉取精确 amd64 manifest 后，以 `docker image inspect` 读取 OCI revision、版本与创建时间；再通过 `--network none`、显式入口调用镜像 venv Python，读取到 Python 3.14.8 和 `cpython-314-x86_64-linux-gnu`。容器内解析随包 `settings.yml` 仅用于核对默认启用状态。未启动 SearXNG 服务，没有搜索请求或引擎出口测试。用旧镜像默认入口尝试传入 `python --version` 时，入口脚本仍启动了服务并尝试写入只读层，之后因断网无法加载远端数据；该次尝试已停止，不作为镜像启动成功或失败的结论。后续完整启动验证需要单独提供适配只读约束的临时配置、联系人字段和数据缓存。

## 中文适配器

以下静态复核覆盖 2026-12-19 镜像的随包配置、请求代码和解析逻辑，不代表服务商当前可用性、响应质量或验证消耗已经实测。下表中的时间范围是 SearXNG 向上游传递的参数，提供方实际采用的时间语义仍需样本验证。

| 候选 | 固定源码观察 | 评估结论 |
| --- | --- | --- |
| [百度网页](https://github.com/searxng/searxng/blob/d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504/searx/engines/baidu.py) | 网页模块声明支持 day/week/month/year，通过基于当前 Unix 时间的秒数构造时间上下界；通用搜索和图片查询走不同参数。解析结果可能带 `time` 日期字段，并识别验证码重定向。随包网页、图片及开发分类配置均停用。 | 仅保留为搜索候选。它不同于 #134 百度官方 API；需核实上游日期字段证据、验证码率、出口和查询参数效果。 |
| [搜狗网页](https://github.com/searxng/searxng/blob/d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504/searx/engines/sogou.py) | 声明支持 day/week/month/year，通过 `s_from` 和 `tsn` 传递筛选。结果日期从 cite 文本中匹配年月日；可识别验证码。随包网页及图片、视频配置停用。 | 保留为通用网页候选。cite 日期精度和页面一致性需样本确认，时间范围与验证码行为须测。 |
| [搜狗微信](https://github.com/searxng/searxng/blob/d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504/searx/engines/sogou_wechat.py) | 独立 news 模块，未声明时间范围支持。解析 `timeConvert(...)` 脚本中的 Unix 时间作为 `publishedDate`；随包配置停用。 | 可继续评估为发现入口。该解析值仍需与公众号页面发布日期核对；#82 主路径继续使用已定义的官方 Provider 契约。 |
| [360 网页](https://github.com/searxng/searxng/blob/d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504/searx/engines/360search.py) | 声明支持 day/week/month/year，以 `adv_t` 传筛选；请求在缓存未命中时额外访问搜索页获取 cookie。源码明确记录非中国 IP 可能收到空响应。随包超时 20 秒且默认停用。 | 有额外请求和地域依赖，先测出口、空响应率、验证码与 P95，再考虑 general 路由。 |
| [360 视频](https://github.com/searxng/searxng/blob/d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504/searx/engines/360search_videos.py) | 单独视频模块，不声明时间范围支持；解析结果含 `publish_time` 转换的发布日期。随包默认停用。 | 与网页入口分开评估。不能将日期字段推断为支持时间窗。 |
| [Quark](https://github.com/searxng/searxng/blob/d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504/searx/engines/quark.py) | 通用类别声明 day/week/month/year 时间范围。源码说明短时间内约 9 次请求后可能触发 Alibaba X5SEC CAPTCHA，检测后暂停 900 秒。配置默认停用。 | 保持 operator hold，不因静态时间范围支持而启用。任何测试需明确授权的样本预算、路由和保护身份。 |
| [ChinaSo news](https://github.com/searxng/searxng/blob/d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504/searx/engines/chinaso.py) | 声明 day/week/month/year 时间范围，传 `stime` 和 `etime=now`；news 配置默认停用并标为 inactive。模块文档警告返回链接不是真实目标 URL，存在隐私风险。 | 继续禁用。时间范围能力不足以抵消链接隐私问题，需先解决官方所列问题及下游准入。 |

12 月 19 日镜像的随包[默认配置](https://github.com/searxng/searxng/blob/d32e8c0b9d3457cb8fac222ab7696fe0dd1a7504/searx/settings.yml)和上表所链的引擎源码均已固定到同一提交。

## 升级验收

保留当前固定基线。最新版使用 Python 3.14，与当前 A 工件的 Python 3.12 ABI 不同，不能复用原安装验收。虽然逐模块静态审阅已完成，升级前仍需审阅上游差异对原生解析、保护挂载、模块 provenance、运行依赖及 ABI 的影响，并由 A 交付流程固定新目标工件、锁定依赖及核验运行准入。新引擎需有已批准的 capability、明确的路由与样本上限，再按 [#128](https://github.com/williamxhero/WAG/issues/128) 的对照口径记录成功率、验证码率、P95 和日期证据。尚未执行升级、启用引擎或真实出口复测。
