# SPEC #82 P3：本地中文索引选型与依赖勘探记录

日期：2026-10-13
所属 SPEC：GitHub Issue #82（WAG 中文优先搜索供给增强）
阶段：P3 设计/勘探，仅离线、可逆；未部署生产索引
集成负责人：default/Hermes

## 1. 目标、范围与模式

本阶段的目标是为已获用户确认的订阅来源设计一个最小、可逆的 SQLite FTS5 与 Meilisearch 对照实验。重点是确认中文召回、入库日期验证、90 天保留、转载聚类和 RRF 融合所需的字段与边界，而不是提前建设生产索引。

本任务服务于 Delivery，但交付物只是一份离线设计和实验计划；不把未完成的 P2 依赖伪装成实现结果。

范围：

- 定义两种候选后端使用同一份规范化离线 fixture 的 schema 映射。
- 设计中文分词/预分词对照、日期安全过滤、保留清理、RRF 与转载聚类的可测指标。
- 定义最小实验、可逆切换方式、验收证据和停止条件。
- 记录当前 P2 证据和本地工具勘探的限制。

非目标：

- 不部署 RSSHub、Task Center、SQLite/Meilisearch 常驻服务或生产索引。
- 不抓取 91 条来源、源站 RSS、sitemap、文章页面或公众号内容。
- 不读取凭证，不调用付费 API，不创建调度任务，不改共享代理或生产配置。
- 不替用户删改或冻结订阅清单，不冻结 P0/P1 阈值。
- 不实现分词器、爬虫、索引适配器、聚类器或 RRF 代码；本记录只规定离线实验契约。

## 2. 当前证据与前置依赖

P2 的只读交付已经回填 #82：清单解析为 91 条、route 唯一；T1/T2/T3/热榜计数为 22/11/45/13。公共 RSSHub canary `/gov/zhengce/zuixin` 实际返回 HTTP 403，其余 90 条没有逐项探针；91 条 route 的可用性仍为 `unknown`，页面日期均为 `not_checked`。因此本 P3 不把 91 条清单当作可抓取语料，也不从 403 推导其他 route 失败。

现有日期证据约定继续生效：E1/E2 页面发布者日期才能进入可验证链；URL/sitemap 日期为 E3 辅助，feed/API 声明为 E4，不能单独使 strict 结果变为 `verified`。实验 fixture 必须显式包含这些状态，不能只用干净的已验证样本。

进入任何生产实现前必须同时满足：

1. 用户删改后的订阅清单定稿并在 #82 留痕。
2. RSSHub 部署授权、网络出口和频率边界由用户确认；本阶段不替代授权。
3. 存储/维护负责人和备份、清理、故障恢复边界明确。
4. P0/P1/P2 的相关门槛和接口契约已确认；尤其是日期验证输入输出不能由 P3 自行放宽。

## 3. 默认推荐与可逆决策

默认先做 SQLite FTS5 arm，Meilisearch 作为同 fixture 的比较 arm；这不是生产选型结论。理由是 SQLite arm 可在单文件、单进程、离线 fixture 中完成，删除和回滚边界清楚，较适合小电脑上的最小实验；Meilisearch 仍需作为独立比较，以实测中文分词、过滤和资源开销，而不是凭产品印象决策。

两种 arm 必须使用相同的规范化文档、查询集、日期状态、来源等级、聚类键和计时方法。实验产物只包括临时数据库/导出结果和报告，完成后可删除；不接入 WAG 请求路径。

本机只读勘探显示：PATH 中的 sqlite3 为 3.50.6，但该 CLI 没有可用的 FTS5 module；本机也没有 `meilisearch` 可执行文件。该结果只说明当前探针环境不能直接作为候选运行时，不是对目标部署环境的结论。下一阶段需在隔离的、明确版本的运行时中确认 FTS5 编译选项和 Meilisearch 镜像/二进制版本；若需新增常驻依赖，必须重新过授权门槛。

## 4. 规范化离线 schema（拟议，不执行）

规范化文档（两种 arm 的共同输入）至少包含以下字段：

| 字段 | 类型/约束 | 用途 |
| --- | --- | --- |
| `document_id` | 稳定字符串，唯一 | 文档身份；不可用临时行号替代 |
| `canonical_url` | 字符串，规范化后唯一候选 | 去重、证据 URL、回溯 |
| `source_id` | 字符串 | 订阅来源身份 |
| `source_name` | 字符串 | 展示和审计 |
| `source_tier` | `T1`–`T5`/`platform` | 排序权重，不作为日期过滤 |
| `route` | 字符串或 null | RSSHub/来源路由回溯 |
| `title` | 原文字符串 | 展示、分词输入 |
| `body` | 原文字符串或受限摘要 | 分词输入；不要求保存完整正文 |
| `title_tokens` | 预分词字符串或 token 数组 | SQLite FTS5 预分词 arm；Meili arm 保留同一逻辑输入用于对照 |
| `body_tokens` | 预分词字符串或 token 数组 | 同上 |
| `language` | `zh`/`zh-Hant`/其他 | 查询扩展与分组 |
| `published_at` | ISO 8601 或 null | 仅 E1/E2 页面证据可填入验证字段 |
| `published_on` | `YYYY-MM-DD` 或 null | 日精度 strict 比较 |
| `date_precision` | `instant`/`day`/`month`/`unknown-timezone`/null | 防止把日精度伪造成时刻 |
| `date_evidence_level` | `E1`–`E5`/null | 日期证据审计 |
| `date_status` | `verified`/`claimed`/`unknown`/`out_of_window`/`blocked` | strict 过滤只允许 `verified` |
| `evidence_url` | 字符串或 null | 日期证据回溯 |
| `checked_at` | ISO 8601 或 null | 验证时间 |
| `fetched_at` | ISO 8601 或 null | 获取时间，仅用于审计/兜底保留 |
| `indexed_at` | ISO 8601 | 入库时间 |
| `expires_at` | ISO 8601 | 90 天清理边界 |
| `content_hash` | 稳定哈希或 null | 内容变更检测，不用于身份替代 |
| `cluster_id` | 字符串或 null | 转载簇身份 |
| `cluster_role` | `representative`/`member`/`unclustered` | 展示与质量指标 |
| `cluster_size` | 非负整数 | 聚类诊断 |
| `simhash` | 固定位宽字符串或 null | 聚类输入/回溯 |
| `ingest_status` | `accepted`/`rejected`/`quarantined` | 入库结果审计 |

建议的逻辑索引/约束：

- 全文只索引 `title_tokens` 和 `body_tokens`；`date_status`, `published_on`, `source_tier`, `source_id`, `expires_at`, `cluster_id` 是结构化过滤/排序字段，不混入全文 token。
- `canonical_url`、`content_hash`、`document_id` 不因后端不同而改变语义；后端内部主键可以不同。
- `date_status=verified` 必须同时有允许的证据级别、有效日期和 `checked_at`；`E3`/`E4`/无日期只能是辅助或非 verified 状态。
- `ingest_status=rejected` 不进入可检索集合；`quarantined` 可保留在审计表，但不得进入 strict 结果。

### 4.1 SQLite FTS5 映射

离线实验的建议表（伪 DDL，仅用于设计）：

- `documents`：保存上述非全文字段和原文/摘要。
- `documents_fts`：FTS5 external-content 或独立表，列为 `title_tokens`, `body_tokens`，并保存 `document_id` 关联值。
- `source_documents`：可选的来源/路由元数据表。
- `rank_observations`：每次查询、每个来源/后端的 `query_id`, `document_id`, `rank`, `raw_score`。
- `cluster_observations`：`cluster_id`, `document_id`, `role`, `simhash`, `cluster_size`。

FTS5 默认 unicode61 是否能满足中文词边界不能假定；实验必须比较“后端默认输入”和“应用侧预分词输入”两种明确 arm。若目标 SQLite 构建没有 FTS5，实验应记录 capability gap 并停止，不通过增加生产脚本或临时插件绕过。

### 4.2 Meilisearch 映射

使用与 SQLite 相同的规范化字段作为文档 JSON；将 `document_id` 设为稳定 primary key。只把 `title_tokens`/`body_tokens` 和必要展示字段放入 searchable attributes；将 `date_status`, `published_on`, `source_tier`, `source_id`, `expires_at`, `cluster_id` 设为 filterable attributes，将展示和排序需要的字段设为 sortable/displayable。具体设置必须绑定实验所用 Meilisearch 版本并在报告中记录，不能把未实测的中文 tokenizer 行为写成保证。

Meilisearch arm 仅在隔离实例运行；实验结束删除实例和数据卷。不得因“需要比较”而写入现有部署、开放端口或创建常驻任务。

## 5. 最小可逆 fixture 计划

不抓取真实来源。由手工/脚本生成一份版本化、无凭证的合成 fixture，建议 48 条文档和 24 条查询，足以覆盖边界而不声称代表 91 个来源：

- 24 条中文新闻/政策文档：含分词歧义、专名、数字、繁简体、英文缩写和同义表达。
- 8 条同标题或近标题转载：至少 3 个来源层级，预置 2 个转载簇和 1 个不应聚类的相似标题对照。
- 4 条公众号/平台形态文档：只用于字段和过滤测试，不表示真实平台可抓取。
- 4 条境外中文/繁体文档：测试语言字段和繁简查询扩展。
- 4 条噪声文档：侧栏/评论/相关推荐日期、错误日期或正文无日期，必须保持 `unknown`/`blocked`，不能成为 strict 命中。
- 4 条边界文档：窗口起点、窗口终点、未来日期、90 天到期点。

每条 fixture 预置人工期望标签：`relevance_grade`、期望查询集合、`expected_date_status`、`expected_cluster_id`、`expected_representative`。fixture 还应包含相同内容的 URL 规范化变体、重复 feed item 和缺少 `published_at` 的记录，以验证幂等和拒绝/隔离行为。

fixture 文件只包含公开的合成文本和固定时间戳；不得复制真实文章正文、真实用户数据、凭证或未授权抓取结果。

## 6. 最小 benchmark 矩阵

每个 arm 在同一机器、同一 Node/Python/后端版本、同一冷/热缓存条件下各运行 3 次，报告中保存原始计时和版本信息，不把一次运行当成稳定结论。

### 6.1 中文召回与分词

- 查询类别：精确词、无空格中文短语、长尾专名、数字/英文混合、繁简变体、同义词、来源限定。
- 指标：`recall@10`, `MRR@10`, 命中文档数、未召回查询数；另记录 tokenization mismatch（期望概念被拆散或粘连）。
- 对照：SQLite 默认 tokenizer、SQLite 应用侧预分词、Meili 当前版本默认行为；不能混用查询扩展或排序参数而不记录。
- 质量闸门：任何候选若在包含明确期望命中的 fixture 查询中产生 0 召回，必须解释为分词/字段/过滤问题并修复或标记不适用；未达到预先冻结的质量阈值时不选为生产方案。阈值由 P0/P2 后续确认，P3 不擅自降低 #82 原阈值。

### 6.2 日期安全与窗口过滤

- 构造 verified、claimed、unknown、blocked、out_of_window，以及日精度/无时区/冲突日期样本。
- 对 strict 查询检查：结果必须全部 `date_status=verified`，窗口边界符合 `published_at`/`published_on` 精度语义，E3/E4 不得漏入。
- 验收证据：0 条未验证结果漏入 strict；0 条未来日期被当作当前已验证；每条被排除文档可解释原因。

### 6.3 90 天保留与幂等入库

- 索引对发布声明分别检查抓取时刻和查询窗口。精确发布时间不得晚于该快照的抓取时刻，日精度不得晚于抓取时的吉隆坡自然日。超前的声明保留作诊断，不能计算保留期、进入严格结果或为转载作日期证明。重放同一快照不改变这一判断。再次实际抓取时，可以按新的观测时间重新核验相同正文。历史窗口可用后来抓取的页面复验。
- 正式清单必须提供 `retrieved_at`。仅供直接实验的 `OfflineIndex.ingest` 在未传 `observed_at` 时将调用视为一次新观测，不能用来模拟旧快照重放。
- 运行一次重复导入、一次更新同 URL、一次过期清理和一次重启/重新打开数据库（SQLite）或重新建立隔离索引（Meili）。
- `expires_at` 优先按有效发布日期计算；无有效发布日期的隔离记录使用 `indexed_at` 作为有界兜底，且仍不可进入 strict。清理只删除 `expires_at < now`，对边界点使用固定时钟测试。
- 验收证据：重复导入不增加逻辑文档；清理后 100% 过期记录消失、0 条未到期记录误删；审计统计保留删除计数和原因。

已确认批次的定时维护只按已有到期时间清理。升级提取规则后，可在停止写入的离线副本上执行以下命令，生成使用新规则的独立索引。

```sh
python3 scripts/spec82-index-ingest.py --rebuild-from /private/old.sqlite --database /private/rebuilt.sqlite
```

使用支持硬链接的本地文件系统和未占用的输出路径。命令复制预分词索引及收件箱回执，先删除已过期记录，逐批核对留存 HTML 的 SHA-256，按原观测时间重新提取，再清理本次校正后到期的记录。缺少原始观测、摘要不一致或校验失败时不发布副本。输出的 `processed` 为重新提取的数量，`removed` 包括两次清理删除的文档 ID。核对检索、日期和回执后另行决定切换。命令不会切换运行中的索引。

### 6.4 转载聚类与 RRF 所需字段

- 对每个 query/arm/source 保存 `query_id`, `document_id`, `source_id`, `rank`, `raw_score`, `cluster_id`, `cluster_role`, `source_tier`。
- 离线用固定公式计算 RRF（例如记录 `k`、各路 rank 和 tie-break 顺序），检查重复执行结果字节级/排序级稳定；公式参数在实验开始前固定，不能为某个后端临时调参。
- 验收证据：每条返回结果都能追溯到来源与原始 rank；合并后可解释独立来源数；同一转载簇的代表和成员关系可回溯；同分时按固定 `source_tier`, `published_at`, `document_id` 规则稳定排序。

### 6.5 资源与运维观察

仅测离线导入、查询、批量删除的 wall time、数据库/索引大小、峰值内存和失败可恢复性。这里不先设未经用户确认的硬资源承诺；若任一 arm 需要常驻服务、额外外部网络、未授权凭证或无法在隔离环境清理，直接标记为本阶段不适用。

### 6.6 本地查询扩展

`scripts/spec82-index-search.py` 的 `--convert-chinese` 使用所选 Python 环境中的 OpenCC 提供双向繁简转换。使用 `--expansion-config <JSON 文件>` 传入维护者核对过的实体别名和科技英文查询。 [OpenCC Python API](https://github.com/BYVoid/OpenCC#python)

```json
{
  "aliases": [["宁德时代", "CATL", "300750"]],
  "technology": {"固态电池": "solid-state battery"},
  "github_projects": {"northwind/core": ["Wind", "Wind.js", "北风"]}
}
```

别名按完整索引词元匹配，科技英文映射按完整查询匹配，每次最多追加一个英文查询。检索先处理原查询，再追加最多六个不重复的变体。候选按文档去重，经过同一来源融合、转载聚类和 strict 日期判定。两个选项默认关闭。模型重排待目标机器资源和独立评测确认。

同时启用 `--ascii-fallback` 时，若整句及原查询的英文关键词均未命中，检索器还会逐个尝试纯 ASCII 扩展。每个扩展须独立达到原有的词项匹配门槛，不能跨别名拼凑。先按扩展顺序取各自第 1 名，再取各自第 2 名，依此类推。按文档去重后最多保留 20 条。strict 模式下，只有原有中文片段和字段回退也未找到候选，才尝试英文扩展的关键词检索，避免过期文章挤掉可验证的结果。带中文限定词的扩展不进入这一步。例如“固态电池”可尝试 `solid-state battery` 的分散词项，而“固态电池回收”不会因为“固态电池”有英文别名就忽略“回收”。

可选的 `glossaries` 按产品配置中文术语，例如 `{"glossaries":{"wind":{"数据库":"database","表格":"tables"}}}`。原查询须命中恰好一个已配置产品词和至少两个不同、互不重叠的术语。同一位置优先匹配较长术语。整句 `technology` 翻译优先。术语扩展只保留产品和命中的译词，可能丢失其他限定词，需逐题检查相关性。仓库别名允许版本号位于项目名与厂商之间，仍须满足别名中的厂商限定。

`eval/spec82-technical-vocabulary.json` 仅供显式选用的离线实验。维护词表时请使用独立术语和项目别名，避免写入评测题、答案或目标网址。生产启用前仍须独立验证。网关以 `python3 -E -s` 启动检索，OpenCC 需安装在该解释器环境中。

### 6.7 对最终索引结果计分

`python scripts/spec82-index-acceptance.py --plan <labels.json> --database <index.sqlite> --publishers <publishers.json> --now <ISO 时间>` 将现有 SQLite 索引复制为只读评测快照，逐条调用本地索引的正式查询 CLI。快照、来源注册表和计划都记录 SHA-256。

计划的 `queries` 数组为每条查询指定 `id`、`query`、`language`、`category` 和 `expected`。类别使用 `general`、`news`、`strict_day`、`long_tail` 或 `platform`。`expected` 逐条列出期望的规范 URL，strict 查询须另写人工标注的 `published_on`。可选的 `window` 指定日期口径，`source` 限制参与排名的来源。其他来源的留存原文仍可约束同簇的 strict 发布日期。

[Golden v1 候选标注集](../eval/spec82-golden-v1.json) 含 150 条查询。普通、新闻、严格日期、长尾和平台各 30 条，每类含 21 条中文、9 条英文。每条标注一个目标 URL 和核对来源。严格日期依据出版者页面的发布日期字段，保留字段名和原值。部分教育部页面以发布者实际返回的 HTTP URL 标注。发布记录可通过维护者的发布订阅核对，公众号目前只有一条源自既有转载归档的归属标注。其余平台题主要覆盖开源项目发布和技术社区。

[Golden v2](../eval/spec82-golden-v2.json) 保留原有 150 条查询、顺序和全部日期标注。唯一的标注修订是 `long_tail-zh-02`。香港天文台[《曆法》](https://www.hko.gov.hk/tc/gts/time/calendarinfo.htm)介绍农历闰月，整世纪年份的公历置闰规则见[《閏年》](https://www.hko.gov.hk/tc/gts/time/basicterms-leapyear.htm)。修订版记录后者的 URL 和标题。

新评测使用 `--plan eval/spec82-golden-v2.json`，文件 SHA-256 为 `a3b082c2b36045ff79ca05485157dab8147a0cc32aac3910d4b3e0bc9bfcfcfc`。复现原有报告时沿用冻结的 v1 字节及其摘要。即使严格日查询内容相同，也不能把 v2 文件传给绑定 v1 摘要的日期计划。原有 328 篇快照没有收录修订后的目标页，该题在 v2 中仍计入 150 条总分母，计为缺页。对比排序时固定标注版本，避免把留存目标数变化计作检索改进。

历史 `strict_day` 查询用 `window: calendar_today` 和带时区的 `reference_clock` 固定 Asia/Kuala_Lumpur 当天。评测器校验标注日期与回放时钟的当地日期一致，并在每条结果记录 `evaluated_at`。其余查询沿用 `--now`。评测使用匹配日期的留存索引快照，独立的来源覆盖、公众号验收及线上指标仍待核对。

每条结果报告冻结目标 URL 中实际入库的数量和在查询时钟下仍可检索的数量。后者使用同一份快照、保留期限和来源过滤。另报告可检索标注的 Recall@10，便于判断差异来自文档覆盖还是召回排序。总体 Recall@10 仍使用完整冻结标注作为分母。

`reprints` 可为同一查询声明多个 `left`、`right` URL 对，以及它们是否应 `together`。报告分别记录合并正确、误合并、误拆分和未观察。相互矛盾的转载标注会被拒绝。Recall@10、MRR@10 和首条相关率按用户实际看到的前十个位置计分，同一 URL 只在首次出现时获得召回信用。前十条也报告代表出版者数与已标注转载簇的最大露出次数，转载成员和日期见证不增加来源计数。查询超时、执行失败、无效响应及空结果都保留在原分母。报告使用冻结计划作为输入，真实样本覆盖仍需独立审核。

使用 `--expansion-config` 或 `--convert-chinese` 可评测开启扩展的同一计划。报告同时记录词表快照的摘要和繁简选项，用于与关闭扩展的回放比较。

查询或评测命令可用 `--han-fallback` 验证中文片段补充召回。原查询和已配置变体都没有候选时，SQLite FTS5 才查询双字片段。结果须至少匹配查询中两个不相交的片段，每次最多检查 80 个候选并保留 20 个进入既有融合。来源限制、转载聚类和 strict 日期判定继续应用。默认关闭，真实语料的增益和误召回仍需独立评测。 [SQLite FTS5 词组规则](https://www.sqlite.org/fts5.html#fts5_phrases)

普通查询同时启用 `--han-fallback` 和 `--convert-chinese` 时，先检索原文，再用 80 条检查额度的余额依次检索 OpenCC 生成的不同写法。每种写法必须独立匹配两个不相交片段，不能把简体和繁体各一处拼成命中。各自按覆盖度排序后，从原文开始轮流取同一名次，按文档 ID 去重，合计最多 20 条。原文用满额度时不再追加检索。实体别名和英文翻译不参与这一步，严格日期查询仍只用原文做中文片段回退。

`--ascii-fallback` 可对无短语候选的英文或中英混合查询补充检索。过滤常见英语功能词，要求候选命中至少三分之二的不同完整词项，最少命中两个，优先按标题和全文的词项覆盖度排序。只保留前 20 个候选进入同样的来源融合和日期判定。若两种补充模式同时启用，ASCII 词项没有候选时再按中文片段回退。此选项默认关闭。

可用 `--corpus-rank` 评测跨源融合时保留整个索引的候选顺序。每个转载簇按其中参与排序的最高全库名次增加一次倒数排名分，独立出版者计数继续使用各来源贡献。仅用于证明原发日期的留存页面没有排序分，且 strict 的日期过滤继续先于结果截断。此选项默认关闭。

同时启用 `--strict`、`--han-fallback` 和 `--corpus-rank` 时，中文片段补召回仍按覆盖度选出最多 20 条候选，再按 FTS5 的 BM25 分数从小到大排序，同分保留原序。来源内排名和全库排名使用此顺序。这样，“今天发布的”等常见片段对排序的影响较小。未启用全库排序或非严格查询仍沿用片段覆盖度顺序。网关的可选本地严格检索路径已传入这三个参数。

可用 `--release-lookup` 在留存索引中查找明确指定 GitHub 项目和版本的发版查询。`owner/repo` 限定仓库归属。只写项目名时匹配仓库名，也接受发版标题正文中出现的仓库所有者名称。完整发版 URL 和带仓库前缀的 tag 按原样匹配，普通版本号允许 tag 带 `v` 或仓库前缀。索引中缺少指定版本时返回空结果。查询继续应用来源、留存期限和 strict 日期规则。搜索与离线验收均可启用此选项，默认关闭。

当项目名与仓库名不同，可在 `--expansion-config` 中用 `github_projects` 将维护者核实过的项目别名绑定到完整仓库名。上例为合成示例。启用 `--release-lookup` 后，`GitHub Wind release v1.2.3` 和 `北风官方仓库版本 1.2.3` 仅查询 `northwind/core`。查询必须含发版意图和单一版本。未写 GitHub 时只接受带有“官方仓库”的已登记项目查询。原文中的明确仓库或发版 URL 优先，带前缀的完整 tag 保留大小写。没有找到相应发版时不回退到其他版本。

项目词表最多 256 个仓库，每个仓库 1 至 6 个别名。重复 JSON 键、跨仓库重名和单独作为名称的平台词或版本号会导致配置校验失败。名称不区分 ASCII 大小写，重叠时采用覆盖短名的完整长名。原文独立命中多个不同仓库的别名时返回空结果。维护者应避免使用多义短名。配置只用于本地查询和离线评测，验收报告记录配置摘要，网关不会自动加载实验词表。

可用 `--portal-ranking` 将标题与明确的官网查询相符、且匹配强度最高的留存首页提前。候选来自站点根路径、语言首页或索引入口，继续按注册来源限制。匹配并列时沿用常规排序，普通候选继续参与融合。strict 查询沿用日期排序流程。搜索和离线验收均可启用此选项，默认关闭。

英文机构标题末尾的括号缩写可省略。若首页声明的站点缩写与域名的一段一致，查询可以使用该缩写。使用完整机构名时，还须在页面正文找到与缩写相符的全称。英文首页、门户与官方数据入口均使用这些匹配条件。

另有两类查询可使用新入库或从归档重建的 `portal_hints`。英文机构缩写加 official … information 的查询要求根首页标题、站点名和域名分段同时匹配缩写，全部主题词命中唯一首页描述的前 512 个字符。中文询问某机构发布的两类文件在哪里查原文时，首页或一级目录标题须包含一个主题，两个不同的图片链接标签分别包含两个主题，标签须完整匹配机构名、主题和入口后缀（库、文件库、汇编或目录），其中一个标签可省略机构名或改用国家、地区、地方、全国。仅保留同协议、同端口、本站或其子域的库、汇编或目录标签，最多 32 个，每个最多 80 个字符。

这些提示只参与非严格查询的可选排序。入库不访问链接，不将提示写入正文、全文索引、转载特征或日期证据。旧索引缺少提示时仍可查询。命中页面仅表示找到相关入口，无法据此验证目标文件的内容、日期或发布方身份。

中文简称仅用于完整的官网导航查询。可在 `--publishers` 的对应来源记录中增加 `portal` 对象，填写规范首页 `url`、完整首页 `title` 和经核实的 `aliases` 字符串数组。只有来源、首页地址和标题均与登记一致时，登记简称才参与排序。旧注册表可继续使用。明确询问某机构的新闻、公告等发布渠道时，须与首页上的机构全称一致。

启用 `--ascii-fallback` 时，strict 查询在常规 ASCII 补召回为空后，可再用省略英文发布时间短语（如 `published today`）的主题词查找。结果仍使用调用时指定的日期窗口和页面证据判定。

严格查询在聚类和页面日期核验后判断是否需要继续补召回。若短语只命中过期、日期不明或被更早原发日期排除的稿件，继续尝试已启用的英文词、中文片段、字段匹配和英文扩展词。各轮候选从同一份 SQLite 读取快照中预取，按文档 ID 去重，留存文章只扫描和传输一次。后续候选在前几轮只作日期见证，不参与排名。各轮复用标题和正文指纹，首次出现已验证结果就停止聚类。指定 GitHub 发布版本的查询即使无结果也不会扩大匹配范围。

`--field-fallback` 可在短语召回为空时合并完整英文词和二至四字中文片段。SQLite FTS5 的 BM25 对标题赋予较高权重。候选须匹配至少两个不相交的查询片段，纯英文查询还须覆盖至少一半词项。最多检查 80 条并保留 20 条。常规结果为空时可采用新候选，或在非 strict 查询中将匹配得分超过次名两倍的候选提前。原候选继续参加来源融合。strict 查询继续使用页面证据和请求窗口。查询和离线验收均可启用，默认关闭。

同时启用 `--field-fallback` 与查询扩展或繁简转换时，词项召回也使用这些变体，保留繁简转换后的连续汉字。候选需要在同一个查询变体内满足片段匹配条件，词项总数上限为 240。若原文匹配已有明确领先结果，且加入变体后同一页面仍最相关，则保留该优先顺序。

### 6.8 Task Center 定时入库

`scripts/spec82-index-maintenance.sh --inbox ABSOLUTE_INBOX ABSOLUTE_DATABASE` 是 Task Center 的 `shell_file` 入口。它按数据库路径取得互斥锁，读取私有收件目录的 `current.json`，在同一 SQLite 事务中完成快照入库、90 天清理和批次确认。同一数据库发生调度重叠时，后一次返回 75。脚本使用发布目录自带的 Node 运行时和页面证据模块。手工重放可继续直接传入 `ABSOLUTE_MANIFEST ABSOLUTE_DATABASE`。

下列 JSON 按 Task Center 的任务请求结构填写，路径用于说明部署布局。任务启用前由部署验收确认实际工作目录、执行账号、快照生产者和已准入来源。 [Task Center API](https://github.com/williamxhero/task_center/blob/84074f987fd2913bf75b532925d053f7da226b20/docs/README_agent_api.md)

```json
{
  "task_id": "wag-spec82-index-maintenance",
  "name": "WAG 本地索引入库与保留",
  "enabled": false,
  "schedule_type": "cron",
  "schedule_value": "*/15 * * * *",
  "executor_type": "shell_file",
  "script_path": "/data/web-access-gateway/scripts/spec82-index-maintenance.sh",
  "working_directory": "/data/web-access-gateway",
  "argument_text": "--gateway --inbox /data/web-access-gateway/data/local-index/inbox /data/web-access-gateway/data/local-index/index.sqlite",
  "timeout_seconds": 120
}
```

快照生产者在同一 `0700` 收件目录导出批次和 HTML，再调用 `scripts/spec82-index-maintenance.sh --gateway --publish-batch ABSOLUTE_BATCH ABSOLUTE_INBOX ABSOLUTE_DATABASE`。交接会重新核查快照摘要，并按入库规则校验文档字段和页面 URL，随后原子发布原始 manifest 字节。字段无效时保留原 `current.json`，修正源批次后可重提。只有前一批已在同一数据库完成确认，下一批才可以替换 `current.json`。重复提交已确认的批次返回 `already_acknowledged` 或 `already_current`。

网关使用的库在发布和定时消费两端都加 `--gateway`。数据库须为规范绝对路径下的 `index.sqlite`。预先在同目录放置经核准的 `publishers.json`，覆盖所有未到期记录及新来源。生产者按准入策略把 `registered_publisher` 写进每条新文档。发布前及消费时校验来源、出版者和层级，写入事务还会检查留存数据与登记表是否一致。失败不确认新批次。若发布后登记表缺项，核实后恢复完整登记表再重试。更新登记表应与维护任务共用 `index.sqlite.schedule.lock`，以免在同一任务内切换版本。单批导出的登记表可能仅含部分来源，不能直接覆盖全库登记表。

已入库的旧记录仍按来源及层级核验，无法追溯其原出版者。切换前暂停生产者，核实旧批次与登记表一致。已发布到 `current.json` 的旧批次必须先按旧流程完成确认，不能用重新导出的清单顶替。再以 `--gateway --inbox` 运行一次，应返回 `processed: 0`。未发布的旧批次可按原始准入策略重新导出。独立离线实验可沿用不带 `--gateway` 的命令。

未确认的批次及其 HTML 须保持可读。入库回执中的 `manifest_sha256` 对应该批字节。已确认的当前批次允许清理原快照，随后定时执行继续维护 90 天保留期。首次运行时若没有文档，可先发布 `{"version":1,"documents":[]}`。无效或缺失输入报告失败，入库端只读取本地快照。

批次按到达顺序交接。同一规范 URL 的旧快照晚到时，继续使用最新观测的正文、标题、来源和页面日期证据。身份验证通过的旧快照可以补记更早的首次观测日期，按首次观测计算的保留期随之缩短。按页面发布日期计算的保留期沿用最新证据。

### 6.9 从 web_search 查询已归档的严格日结果

默认关闭。部署时设置 `WAG_SEARCH_EVIDENCE_POLICY=spec82_page_only`，将 `WAG_SEARCH_LOCAL_INDEX_DIR` 指向服务账号可读的受信绝对目录。提供预分词的 `index.sqlite` 和配套的 `publishers.json`，两者均须为常规文件，路径不能经过符号链接。发布摘要记录目录选择，数据由运维维护。网关监听前以实际服务身份通过 Python 3、SQLite FTS5 和 Node 执行只读查询，并检查留存来源与出版者登记表。失败会阻止启动。撤销该环境项并重启可恢复原路由。

例如 `{"query":"经济政策","time_range":"day","time_window_strict":true,"news_mode":"verified","news_window":"calendar_today"}`。省略窗口时按滚动 24 小时查询，仅接受有时区的时间点。吉隆坡自然日允许日精度。只返回有页面 E1/E2 发布证据的前 20 个转载簇，正文最多 1500 个字符。保留代表页实际抓取时间、原始证据地址和规范网址。验证模式按返回的代表出版者登记 ID 计独立来源，报告过滤前簇数、过期、未知和截断数。来源不足时为 partial。现场页面读取和渲染次数均为零。

只有上述严格日条件同时满足且未指定来源、引擎、分类、语言、页码时才选用本地索引。显式自动渲染、排名新闻模式、站点等查询运算符和发布验收沿用原有路径，可能外发。选中本地后不访问出站服务，空结果保持为空，运行中缺库、损坏、超时或注册表不匹配返回 `local_index_unavailable`。查询通过标准输入传递，最长 10 秒且受原请求截止时间约束。此模式只查询已入库资料，历史回放无法证明线上来源供给。

本地结果的 `spec82_evidence.publisher`、`source_tier` 和 `reprint_count` 分别给出代表文章的出版者、登记等级和该簇的转载数。等级用于排序和展示。即使转载页等级更高，也不能把它的等级标到原发文章上。日期证据等级仍单独记录在 `date_level`。

同一篇候选稿可能同时带有原题和转载标题。若两篇留存稿分别匹配这两个标题，但彼此不匹配，先按可核验的页面发布日期从早到晚纳入留存稿，日期未知的排在最后。每次加入前仍须与簇内所有成员的标题和正文匹配。这样，较晚的转载页即使网址排序靠前，也无法挤掉较早的原发日期。仅作日期见证的留存稿不增加排序分。

### 网关查询扩展

本地严格日查询可单独启用以下两项，均默认关闭。上线前使用同一词表和转换选项运行离线评测。

- 将审核过的实体别名、科技英文查询和项目名配置保存为索引目录下的普通文件 `expansion.json`，最大 64 KiB，格式同 `--expansion-config`。将 `sha256sum expansion.json` 输出的 64 位小写摘要填入 `WAG_SEARCH_LOCAL_EXPANSION_SHA256`。只放置文件不会启用。发布时校验摘要，网关启动和每次查询对即将解析的同一份字节重新校验。变更词表时同步更新摘要并重启，摘要不符时查询返回 `local_index_unavailable`。
- 设置 `WAG_SEARCH_LOCAL_OPENCC=1` 启用繁简双向转换。服务使用的 `python3 -E -s` 必须能导入 OpenCC 并加载两套转换配置。启动探针包含繁简字符，缺少依赖时阻止启动。

每次最多追加六种变体。257–500 字符的查询保留原文，不做词表或繁简扩展。扩展只影响召回，所有候选仍须满足同一日期和页面证据要求。撤销两项环境配置并重启即可保留本地索引、停用扩展。

## 7. 选择、回滚与停止条件

选择规则（仅适用于实验结束后的候选结论）：

1. 先过安全正确性：strict 日期过滤、90 天清理、幂等导入和可追溯字段不得有未解释失败。
2. 再比较中文召回/分词、延迟、内存、索引大小和维护复杂度；只在同一 fixture、同一查询集上比较。
3. 若质量接近，优先 SQLite FTS5 单文件方案，理由是本地部署面和回滚面更小；若 SQLite FTS5 在目标构建不可用或中文召回明显不达标，才考虑 Meilisearch。该偏好不是跳过实测。
4. 结论必须写明 fixture 规模、版本、配置、原始指标和未知项；不能以合成 fixture 证明 91 个真实来源已经可用。

立即停止/不晋级条件：

- 任一候选无法保证 strict 结果只含 `verified`，或无法验证 90 天删除边界。
- 目标运行时没有 FTS5，或 Meilisearch 需要未批准的常驻服务/端口/存储运维；记录 capability gap，不添加生产 workaround。
- 需要抓取真实 91 条来源、读取凭证、部署 RSSHub/Task Center、修改生产配置或绕过反爬才能继续。
- P2 清单未由用户定稿，RSSHub 部署授权或存储维护边界缺失。
- 聚类/RRF 字段无法逐条回溯，或重复运行排序不稳定且无明确修复方案。
- 实验结果只在某一后端私有字段/私有排序参数上成立，无法保持共同输入和可逆切换。

回滚：实验只使用临时 SQLite 文件或隔离 Meilisearch 数据卷；删除文件/数据卷即可回滚。不得执行生产 schema migration、替换现有搜索路径或开启常驻服务。

## 8. 验收证据、部署/合并结果与限制

本阶段设计验收标准：

- 本记录明确目标、非目标、P2/RSSHub/存储依赖、SQLite FTS5 与 Meilisearch 的最小可逆实验、中文分词、入库日期验证、90 天保留、RRF/转载聚类字段、选择规则和停止条件。
- 本阶段不产生生产代码、生产配置、常驻任务、外部抓取或凭证副作用。
- 选型结论在实验实际运行前保持“未决”；本记录的 SQLite 优先只是可逆实验顺序建议。

实际已完成的只读核验：读取 #82 及最新 P2 回填；读取现有 `gateway/news-verified.mjs` 与 `gateway/news-feed.mjs` 的证据语义；检查本机 `sqlite3`/PATH 工具。未运行 Meilisearch，未执行真实 feed/page/API 请求。

测试/验证：本任务为设计记录，无源码改动，因此没有可宣称通过的代码测试。对现有 P2 交付的测试结果以 #82 原评论为准：focused news tests 32/32 通过；全量 `npm test` 为 404 项，其中 376 通过、25 失败、2 cancelled、1 skipped，不能报告为全量通过。

部署/合并结果：无部署、无生产变更、无合并；本记录作为 P3 离线设计交付，待用户门槛满足后才能创建实现卡。

限制：未确认目标主机的 SQLite 编译选项、Meilisearch 版本和中文分词实际效果；合成 fixture 不代表真实来源质量；91 条订阅仍未逐源抓取或日期抽样。上述未知项必须在授权后的独立实验中补证，不得提前填写为通过。
