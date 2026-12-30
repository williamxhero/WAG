# SPEC82 P0 基线与阈值校准依据

[WAG #132](https://github.com/williamxhero/WAG/issues/132) · 2026-12-25

## 12 月 24 日受保护出口对照

12 月 25 日用 `scripts/spec82-p0-baseline-score.py --batch` 分别复算两个目录的 `*-q*.json`，结果与各自保存的汇总一致。表中分数为非空次数除以确认尝试次数，P95 为全部有计时的尝试，按毫秒取整。

| 原生工件与报告 | 引擎 | 直连非空 | 代理非空 | 直连 / 代理 P95（毫秒） |
| --- | --- | ---: | ---: | ---: |
| [138dd9](../reports/spec82-p0-baseline-20261224/README.md) | Yandex | 5/5 | 5/5 | 2524 / 2970 |
| 138dd9 | ChinaSo News | 4/4 | 4/4 | 456 / 363 |
| 138dd9 | Bing | 0/1 | 0/1 | 251 / 210 |
| [ec7caa](../reports/spec82-p0-ec7caa-20261224/README.md) | Yandex | 2/2 | 2/2 | 2024 / 1913 |
| ec7caa | ChinaSo News | 1/1 | 1/1 | 295 / 240 |
| ec7caa | Bing | 0/1 | 未尝试 | 228 / — |

首批 12 对中，Yandex 和 ChinaSo News 各有一对受限流保护，未计入实际尝试。第二批 4 对中，Bing q008 直连拒绝重定向后停止，未执行代理请求。不同工件的样本保持分开。两批都属于 #128 的 50 题设计，不能代替 150 题网关评测、严格日期验证或生产阈值校准。

## 历史基线复核

### 150 条网关评测的复算方式

同一组回执必须使用相同的保护工件、注册表和配置。评分器核对每份有效保护摘要的三个摘要值，在 `protection_identity` 中记录它们。没有有效摘要时该字段为 `null`。传输失败和派发前拒绝仍计入分母。跨版本比较时，将切换前后的回执分别交给 `--baseline-captures` 和 `--captures`，不要把两组回执合并评分。

使用 `python scripts/spec82-gateway-benchmark.py --plan` 生成固定的 UTF-8 JSON 计划。程序不发送请求。计划绑定 [golden v2](../eval/spec82-golden-v2.json)，输出字节的 SHA-256 为 `745d0edf2659980caca68dd92a045d35574dc56cf7440c29485d3f2e1b28c9ed`。保存时保留 LF 换行。普通、新闻、严格日期、长尾和平台各 30 条，每类中文 21 条、英文 9 条。只有一条标注 URL 属于微信公众号，不能把所有平台查询当作公众号。

在仓库中生成计划并复算。仅在确认本机 8930 端口为受保护的 WAG、采样窗口和额度有效时，才可用 `node gateway/spec82-gateway-capture.mjs --live-once plan.json general-zh-01 PRIVATE_DIR` 采集一个非历史题。令牌从 `GATEWAY_TOKEN` 读取。使用仓库外的私有目录，Windows 需事先限制目录 ACL。同一批始终使用同一目录。一次调用只有一个 MCP 搜索，网关可能向多个引擎发请求，不能按一条外发请求计费或核算额度。耗时从工具调用开始计算，初始化失败则记录连接耗时。

生产机监听直连主机名时，可在同一受控 shell 中设置 `GATEWAY_EVAL_URL=http://yosef-server:8930/mcp`。采样工具只接受 `http`、`/mcp`、8930 端口及 `localhost`、`127.0.0.1`、`yosef-server`，拒绝凭据、查询参数、其他路由和未知主机。该变量不能扩大采样范围或绕过保护层。

每题保留独占意图文件和同名 JSON 回执。若留下 `pending-or-stopped.json`，停止整批并核对账本与回执，不得换目录重发。

采集器和质量探针独立检查 `provider_attempts`。即使顶层仍标记可重试，任一供应商报告 `rate_limited`、`budget_storage_error`、`budget_period_changed`、`budget_clock_invalid` 或 `budget_clock_regression` 都会停批。单家 `budget_exhausted` 和普通超时本身不触发此规则。网关和严格日期评分均排除停批响应的正向贡献，仍记录未验证结果泄漏。停批检查的 `provider_statuses` 仅列出通过校验的供应商及状态。`official_api.excluded_statuses` 按供应商统计被排除响应中的全部决策，包括同题其他供应商的成功回退。

在原目录运行 `python scripts/spec82-gateway-benchmark.py --inspect-stopped PRIVATE_DIR`。命令只读检查停批标记、意图文件和单题回执是否匹配冻结计划。缺失 intent 副本时返回 `receipt=missing_intent`，若旁边仍有结构合法的单题记录，会附带其只读状态和哈希，并标记 `record_authenticated=false`。有匹配 intent 但缺少回执和空文件分别返回 `missing_record` 和 `empty_record`，完整匹配的回执才返回 `recorded`。不一致或损坏的文件会导致命令失败。`recorded` 仅表示读到了匹配的回执，具体结果见 `status` 和 `protection`。连接失败不能证明后端零发送。所有结果均保留停批标记，仍需独立核对原生账本。示例见[停批核对记录](HANDOFF.md#stopped-spec82-batch-reconciliation--2026-12-27)。

用 `python scripts/spec82-gateway-benchmark.py --captures PRIVATE_DIR/general-zh-01.json PRIVATE_DIR/news-zh-01.json` 合并指定回执。若任一候选或基线回执的解析后父目录存在 `pending-or-stopped.json`，或回执不是独占链接的常规文件，评分器会拒绝整次评分，且不会改变标记或回执。检查停批批次请使用 `--inspect-stopped`，不要移走或复制停批回执来参与普通评分。多文件报告保留各文件摘要和规范化合并摘要。禁止合并不同模式，线上模式最多覆盖 120 题。30 道历史题需单独在固定时钟下回放，全量分母始终保留未测项。

用 `python scripts/spec82-gateway-benchmark.py --captures captures.json` 对私有回执评分。回执的 `mode` 为 `live`、`replay` 或 `synthetic`，`plan_sha256` 为上述计划摘要，`attempts` 为逐条记录。每条保留原 `id`、原 `arguments`、客户端耗时 `elapsed_ms` 和完整 MCP `response`。若未收到响应则用 `failure` 记录 `connection`、`timeout`、`refused`、`upstream_error` 或 `invalid_response`。同一批次禁止重复 ID。历史日期的 `reference_clock` 只用于核验响应时钟，不能作为工具参数发送。回放和线上回执分别统计。

成功率、前十召回和首位标注命中均以计划条数为分母。零结果率分母仅含成功响应。延迟同时报告全部有耗时的尝试及非空响应的最近秩 P95。严格日期沿用页面证据校验，漏出的未验证结果占据原排名。报告中的 `capture_complete` 只表示计划内每条都有回执。主机名数量不能证明独立出版者数量，首位标注命中也不能替代人工相关性。转载簇、标注页日期准确率、实际月成本仍需独立证据。

30 道历史题可用[本地索引回放命令](spec82-subscription-probe.md#replay-the-30-historical-days-offline)单独复算。该计划保留原查询、参考时钟和日期窗口，省略本地索引不支持的外部引擎语言参数。回放耗时只包含本地检索，不能计入线上网关 P95，也不能用回放回执补齐线上分母。

### 单独测量当日严格日期查询

[当日计划](../eval/spec82-current-strict-v1.json) 是独立的 30 题补充样本，含中文 21 题、英文 9 题。全部使用 `calendar_today` 和页面级验证。它不含历史参考时钟或预期网址，不计入 150 题的排名、相关性或历史回放。文件 SHA-256 为 `a36ea892bdb91e393204de0e23d0efe4f727c1007668096758e1581f4d3f6265`。

生产停批期间仅可复算已有回执。下例读取两个文件，可重复传入 `--strict-captures`。每道题只能出现一次。

```sh
python3 -B scripts/spec82-date-benchmark.py \
  --strict-plan eval/spec82-current-strict-v1.json \
  --strict-captures "$PRIVATE/current-zh-01.json" \
  --strict-captures "$PRIVATE/current-en-01.json"
```

仅在解除停批并获准当日采样后，单题采集入口为 `node gateway/spec82-gateway-capture.mjs --strict-day-once eval/spec82-current-strict-v1.json current-zh-01 "$PRIVATE"`。沿用既有单题采集的端点、令牌和目录保护规则。采集器调用本机 Python 评分器复核页面证据。出现未验证结果、保护拒绝、降级或复核失败时保留停批标记，按上文的 `--inspect-stopped` 只读核对。不得换题库、换目录或重发来绕过停批。

评分器绑定计划、模式、原始文件摘要和原生工件身份，并核对服务端判定日期落在客户端采集起止时间覆盖的北京时间自然日内。保持两端时钟同步。查看 `strict_day.input_sha256` 核对输入顺序，多文件总摘要取按序拼接的小写十六进制摘要的 SHA-256。

- `strict_day.latency.p95_ms` 以毫秒记录全部已计时尝试的最近秩 P95，包含失败和拒绝。30 题齐全时取第 29 个值。只有 `live` 模式、30 题均有计时且至少一次完整成功时才与 15 秒上限对照。缺失或非法计时会导致评分失败。
- `latency.nonempty_p95_ms` 统计状态为 `returned` 的非空响应，含部分保护响应。`latency.verified_p95_ms` 只统计获得 verified 命中分的查询。各组样本量分别见 `nonempty_timed` 和 `verified_timed`，没有样本时对应 P95 为 `null`。这两组用于诊断，15 秒上限仍按全部尝试核对。
- `strict_day.thresholds_met` 只描述日期指标。全部题均有回执、至少 24 题有 verified 结果且未验证条数为零时为真。合成结果只用于测试。结合 `statuses` 检查拒绝和失败，延迟或日期单项达标均不能证明整体可用性。

### 分开核算线上题和历史题

用以下命令同时查看两组进度。评分器核对本地回放的固定计划、原始回执、日期证据和零外发计数，重新计算历史指标，不读取已有的 `score.json`。

```sh
python3 -B scripts/spec82-gateway-benchmark.py --captures live/a.json live/b.json --local-replay private/replay
```

- `nonhistorical` 以 120 道非历史题为分母，保留未测题。只有 `mode=live` 才表示线上采集。原有 `overall` 和顶层 `capture_complete` 仍按 150 题计算。
- `historical_replay` 单列 30 道本地回放题、日期验证率、标注命中、非验证条目数和本地耗时 `local_p95_ms`。这组耗时不会进入网关 P95。
- `coverage.both_slices_captured` 只表示两组回执齐全。超时和拒绝都算有回执，不能据此判定验收通过。
- 各组 `partial_responses` 统计带出站保护 `partial` 的有效非空响应。这些响应计入网关成功率。`nonpartial_success_rate` 以全部计划题为分母，仅计无部分拒绝的成功响应。`nonpartial_zero_rate` 只在这些成功响应内计算空集占比。带部分拒绝的空集按异常响应处理。新闻验证中的来源不足与出站保护分开判断。

- 采集器仅对一个明确的部分拒绝允许继续计划：唯一失败引擎必须是 Bing，状态为 `refused`，原因必须是 `cooldown`，其余引擎只能成功或跳过。该响应仍记为 `partial`，不计入 `nonpartial_success_rate`。其他引擎失败、验证码、限流、预算故障、锁冲突或保护状态异常仍会锁住批次。strict-day 中符合此例外的结果会保留为 `invalid_response`，不贡献 verified 查询或标注命中率，后续计划题仍可采集。

- strict-day 的 verified 查询比例以全部计划题为分母。只有正常返回、出站保护未报告 `partial` 且至少有一条 verified 结果的题目计入分子。顶层 `degraded=true` 或 `retryable=false` 的响应不计入分子。逐题保留 verified 证据，所有非 verified 条目仍计入泄漏总数。标注命中的查询比例采用相同规则。

### 复核两组结果的相关性与原发来源

加上 `--local-replay` 后，`combined_quality` 按固定的 150 题计算前十召回率和首位标注命中率。未测、失败和空集均保留在分母中。历史题只有发布日期与网址同时命中标注且通过严格验证才计入召回，未验证条目仍占原排名。逐题的 `mode` 区分线上和本地结果。这组质量分不代表线上可用性或延迟。

在私有目录保存模板。逐题填写首条是否相关、各条原发出版者和转载簇，再用相同的输入文件和顺序复算。历史题附有参考时钟和日期窗口，按当时的查询语境判定。

```sh
python3 -B scripts/spec82-gateway-benchmark.py --captures live/a.json live/b.json --local-replay private/replay --review-template > private/review.json
python3 -B scripts/spec82-gateway-benchmark.py --captures live/a.json live/b.json --local-replay private/replay --review private/review.json
```

`combined_quality.review` 报告首条相关率、至少两家独立出版者的查询占比及前十转载簇超限题号。前两项分母均为 150。复核表绑定线上各文件、历史回执和固定标注集的摘要。仅复核线上结果的旧模板不能用于两组联合复核。模板含查询、网址和标题，请勿提交。

### 逐条核对结果诊断

网关各分组和历史回放的 `diagnostics` 检查成功返回的全部结果，包括部分返回和第十名之后的条目。逐题查看 `outcomes[].diagnostics.invalid_by_rank`，键从 1 开始。只记录名次和异常字段，不复制标题、网址或出版者标识。

每条检查 `provider`、`date_level`、`state` 和布尔值 `cluster_representative`。已验证或窗外结果应有 E1 或 E2，声明日期应有 E4。本地索引还须提供出版者、T1–T5 分级及转载数。网关结果如提供分级或转载数，也会检查取值。聚类代表须有正整数转载数，非代表若提供转载数则须为零。每条异常结果只计一次，`issues` 分项可重复计数。没有结果时 `complete_rate` 为 null。字段完整率与严格日期验收分开计算，仍需人工核对原发来源和聚类归属。

严格日期评分核对返回的 `final_url`、`source.url` 与结果 URL。页面或新闻证据中仍有冲突记录或失败原因时，即使冲突计数写为零，也计入未验证结果。

### 同题对照 P0 与 P1

将两个阶段各自留存的网关原始回执交给同一版本的评分器。两边都可以给多个文件，顺序不影响按题号配对。以下命令仅做离线复算。

```sh
python scripts/spec82-gateway-benchmark.py --captures p1/general.json p1/news.json --baseline-captures p0/general.json p0/news.json
```

两组必须使用同一冻结计划和采集模式。报告中的 `baseline`、`candidate` 保留各自的原始文件摘要、全计划统计、严格日期泄漏数和官方 API 路由统计。先检查各自的缺测、失败、保护状态以及采集时的版本与配置记录。相同计划和模式只能确认题目一致，不能证明环境一致。

顶层 `overall`、`categories`、`chinese` 单列配对结果。只有双方都成功返回且保护状态均非 `partial` 时，才纳入 `paired_successes`。空集是成功响应。其余题计入 `excluded`，逐题状态见 `outcomes`。配对均值和 P95 仅描述这个子集，不能替代全计划验收。

当前每题只有一个标注网址。`expected_at_10` 区分新增命中、丢失、两次均未命中、排名上升、下降和不变。严格日期仍需通过页面证据及标注发布日期校验。`official_api_on_gains` 仅汇总新增命中题的路由记录。结合逐题的 `provider_outcomes` 检查缓存和共同命中，不能据此认定某个 API 导致了增益。

### P1 官方 API 对标注结果的贡献

自动评分保留每题原始排名、命中和路由记录。总体、分组和合并回放的前十召回率与首位标注命中率，以及总体和分组的双主机名覆盖率（`two_host_rate`），均以对应范围的全部计划题为分母。保护状态为 `partial`、顶层 `degraded=true` 或 `retryable=false` 的响应不贡献这些指标的分子。`official_api.excluded_routing_responses` 单列因这些原因未计入 API 贡献汇总的响应数，逐题路由记录仍可复核。

同一评分命令会生成 `official_api`。其中 `responses_with_routing` 只统计携带 `provider_attempts` 的成功响应，空数组表示没有官方 API 路由决策。缺少该字段的历史回执仍参与整体评分，不能据此推断三家 API 均未使用。各家 `statuses` 区分成功、空结果、缓存、超时、未配置和预算拒绝等状态。决策次数不能换算成账单，实际月费用另按[月结流程](providers/release-gate.md#reconcile-a-closed-utc-month)核对。

按原始前十名逐题统计每家 API 返回网址、命中标注网址和独家命中标注网址的题数。同题相同网址合并来源。与 SearXNG 或其他 API 共同命中时，各家均计入命中，均不计入独家命中。独家只描述本次回执中的来源，不能推断禁用该 API 后的表现。严格日期题只计通过验证的结果，标注命中还要求发布日期一致。逐题明细见 `outcomes[].provider_outcomes`。

### 复核首条相关性、独立出版者与转载簇

用同一组原始回执按相同顺序执行两次。第一次生成含原始标题、网址、排名和查询的私有清单。第二次载入复核后的清单。清单应保存在仓库外，标题来自第三方页面，只作待审资料。

```sh
python scripts/spec82-gateway-benchmark.py --captures captures.json --review-template > review.json
python scripts/spec82-gateway-benchmark.py --captures captures.json --review review.json
```

逐题按查询意图填写布尔值 `first_relevant`。逐条核对原文和转载声明，为 `original_publisher` 填写全批一致的原发出版者 ID，为 `cluster` 填写题内稿件 ID。相同稿件的转载沿用原发出版者及稿件 ID。独立报道同一事件可以分属不同稿件。无法核实时保留空值，评分会拒绝未完成的清单。判定依据需另行留存，程序只校验清单与回执的一致性。

复核沿用网关 URL 去重规则。仅片段、跟踪参数或参数顺序不同的链接在同题内须归入同一稿件，全批须归属同一原发出版者。评分保留每条返回记录的原始名次，重复链接仍占用前十名额。

单组和联合复核都要标注部分返回或降级的有效非空响应。若旧模板缺少降级题，需重新生成并补齐。逐题 `eligible_for_rates=false` 表示保留人工判断和转载簇违规，但不计入首条相关率或双出版者比例的分子。`excluded_from_rates` 统计这类已复核题数。

`review.first_relevant_rate` 和 `review.two_publisher_rate` 均以 150 题为分母。后者统计所有返回结果中有至少两个不同原发出版者的查询。严格日期题只有通过日期证据校验的结果可计入这两个指标。按原始前十位统计同稿最多出现次数，`cluster_violations` 列出超过两条的题号。未测题不产生排名，不能凭空的违规列表判定整批达标。

### 旧引擎池实验

从 [2026-10-13 原始记录](wag-pool-ab20-20261013.json)重新分组，共 120 次 HTTP 200 请求，60 个完整配对。每类只用了一条重复查询。两组比较的是默认引擎池与追加 engine 参数，出口没有切换。

| 查询 | 默认组非空 | 追加组非空 | 配对中仅默认 / 仅追加有结果 | 默认 / 追加 p95（毫秒） |
| --- | ---: | ---: | ---: | ---: |
| 中文 general | 2 / 20 | 3 / 20 | 1 / 2 | 3007 / 3007 |
| 英文 news | 0 / 20 | 6 / 20 | 0 / 6 | 443 / 3006 |
| 英文 strict day | 0 / 20 | 0 / 20 | 0 / 0 | 4 / 4 |

两组同时非空的配对仅有中文 general 的 1 组。120 次请求中没有一次出现两个实际产出结果的引擎。strict day 的请求实际使用 `categories=general` 和 `time_range=day`，两组均未产生结果，也没有可供验证的发布日期。

p95 使用最近秩定义。每组 20 次请求时，p95 是排序后的第 19 个值。例如英文 news 默认组的第 19 和第 20 个值分别为 443 和 3005 毫秒，该组 20 次均无结果。

## 校准建议

评分及双版对比报告的 `calibration.checks` 逐项列出样本范围、分母、观测值、建议上下限和 `within_proposal`。样本不完整、分母为零或缺少所需人工复核时，观测值与判断均为 `null`。原始分项统计仍可用于排查。合成和回放结果保留模式标识，所有对照仅供校准，不能据此冻结阈值或判定生产通过。

网关成功率只看 120 道非历史题。中文零结果率按各类成功响应计算，公众号仅有一道标注题。严格日期覆盖率和未验证结果总数按 30 道历史题检查，本地索引回放耗时不计入线上 P95。前十召回、人工首条相关率和双出版者比例按 150 题计算，同簇最大条数只统计已复核的非空题。日期提取准确率和月成本需要另附证据。

1. 保留 SPEC #82 已有阈值，待受保护的同查询、同参数、同时间窗口对照完成后再校准。报告同时给出查询级和尝试级分母，明确每类的独立查询数、重复次数及中止原因。
2. 可用性按实际显示结果、真实解析结果和延迟共同判断。分别报告全部尝试的延迟与非空、可用结果的延迟。超时、验证码、保护拒绝和空结果保留各自计数。
3. 供给评估同时观察实际出结果的引擎和独立发布来源。转载重复不会增加独立来源计数。strict 日期按原页面证据规则核验，并报告有 verified 结果的查询比例及非 verified 泄漏数。保护状态为 `partial` 的查询不贡献 verified 命中，但已返回的非 verified 结果仍计入泄漏数。
4. 真实评测沿用 [#128](https://github.com/williamxhero/WAG/issues/128) 的工件、运行准入、窗口和总请求上限。历史 3 条查询和 [50 条设计查询](../reports/spec82-p0-baseline-20261028/test-queries.json)保持原各自用途。150 条题目的预期结果已固定在 [golden v2](../eval/spec82-golden-v2.json)，实测仍需保留每条查询的中文类别和日期证据。

本次复核的原始文件 SHA-256 为 `16ef4d8fad77211a84c487adf4debec47a0b311baa6b329ce28b973a47dd16e3`。

## 复算受保护的直连与代理记录

对已保存的 `wag.route-probe.v1` JSON 执行 `python scripts/spec82-p0-baseline-score.py /path/to/report.json`。工具只读输入文件，核对计划内每组直连和代理的唯一身份、保守预留和实际尝试计数。输出绑定原始字节摘要，并按引擎、查询类型和出口列出统计。

固定语料的重复观测可用 `python scripts/spec82-p0-baseline-score.py --hourly first.json second.json` 离线汇总。直连和代理分别以进入该次受保护尝试前的 UTC 时间归入小时，按运行模式、原生工件、解析器、引擎、题号和出口分开统计。沿用实际尝试分母、非空率、验证码率和 p95 延迟。相同文件或同一组内重复的开始时间会被拒收。没有逐次时间戳的历史数据、未执行的另一出口单列在 `undated`，不会从文件日期推断小时。此命令不启动采样，不增加题库覆盖，也不解除暂停。

非空率和验证码率用确认已尝试的次数做分母。已尝试但没有计时的样本保留在尝试计数，延迟只用实际计时的样本。分别报告全部和非空结果的 p95。只有两边都确认已尝试才进入出口配对。保护拒绝、未知状态和未尝试的配对分别保留。`synthetic` 标签沿用原报告；该入口不会发请求。

`wire` 同时报告账本预留、连接和 HTTP 尝试。每项给出已确认次数和缺少该计数的样本数。如果有未知样本，已确认次数是下界。代理 CONNECT 与上游 GET 各计一次 HTTP 尝试，连接次数独立统计。已预留但未发出请求的样本保留预留计数。

默认探针每类使用固定查询。重复采样只能描述本次观察，仍需 #128 的 50 条实时基线、另行取得的网页日期证据和待校准的 P0 实测。`eval/spec82-golden-v1.json` 已用于 150 条本地索引及严格日期回放，那组证据属于 P2/P3 离线验收。

## 核对固定查询的采样范围

`python scripts/searxng-route-probe.py baseline-plan` 输出 50 条原设计查询的 ID 和日期要求。用重复的 `--query-id` 可以核对选定批次。输出同时记录查询文件的原始字节摘要和统一为 LF 换行后的固定摘要。

25 条 general 和 15 条 news 可映射到原生探针的类别。10 条 strict day 查询指定 2026-10-26 至 2026-10-28 的历史日期，仍需对应日期的原网页证据。固定日期无法用实时滚动一天的过滤表达。

通过 #128 的工件、运行准入、时间窗口和额度核验后，可为受保护的 `probe` 指定 `--baseline-pair ENGINE QUERY_ID`。每次仅选一个引擎及一个固定 ID，沿用共享账本和停止条件，禁止与重复采样及 news-day 扩展组合。两条出口记录保留相同的查询 ID 和规范化语料摘要。历史日期返回 `unsupported_historical_date`，在启动工作进程前结束。安装验收在断网回环中核对 q002 的直连和代理请求原文。

如果四个引擎都支持并获准执行 40 条 general/news 查询，理论预留上界为每引擎 120 条、合计 480 条，其中代理 CONNECT 和后续 GET 各算一条。采样仍须单独确认已批准工件、引擎准入、窗口、总上限和停止条件。该命令只读仓库查询集，输出的上界用于核算。

安装版原生验收还会在回环环境中复算实际直连和 CONNECT 代理夹具。原生收据保存可复算的 `route_probe_report` 字符串和 `route_probe_baseline`，两项均对应 `synthetic`。回环延迟仅用于核对统计口径。

## 离线汇总固定查询报告（#128）

按引擎核对 40 条 general/news 查询时，先区分以下三组。每个 ID 只属于一组。

| 字段 | 计数含义 |
| --- | --- |
| `coverage.both_attempted_ids` | 直连和代理都确认尝试过。即使返回空结果或拒绝重定向，也保留在比较分母中。 |
| `coverage.incomplete_pairs` | 已有报告，至少一侧未确认尝试。`attempted` 中的 `false` 表示未尝试，`null` 表示未知。 |
| `missing_general_news` | 没有该引擎和查询的报告。 |

`coverage.general_news_queries_per_engine` 合计前两组。例如 12 月 24 日 ec7caa 工件的 Bing q008 只有直连尝试，报告数为 1，双侧尝试数为 0。未完成的配对不能据此自动补发。

已有逐对报告时，执行 `python scripts/spec82-p0-baseline-score.py --batch bing-q001.json bing-q002.json`。输入为各次保存的原始 `wag.route-probe.v1`，每份最多 1 MiB。命令只读本地文件，不启动探针。相同引擎和查询 ID 只能出现一次。混合 live 和 synthetic、不同工件、同一引擎不同解析器、非固定语料或不完整的出口对都会导致整批拒收。

输出 `wag.baseline-batch.v1` 的 `sources` 保留每份输入的 SHA-256、查询 ID、引擎和脱敏状态。`engines` 与 `strata` 分别按引擎、引擎与类别汇总两个出口，从实际尝试的原始记录重算非空率、验证码率和 P95。核算请求量时查看各出口的 `wire`，未知次数不能当作零。`missing_general_news` 仅列缺少报告的 ID，已有报告的跳过或中止需查看 `sources`。`coverage.strict_day` 明确列出未评估的十个历史日期 ID。即使四个引擎均有 40 份报告，仍缺历史日期的网页证据，因此总表始终标记 `partial: true`。该汇总不能证明采样获准或时间窗口合规。
