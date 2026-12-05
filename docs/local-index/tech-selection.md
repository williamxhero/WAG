# 中文本地索引技术选型

[WAG #143](https://github.com/williamxhero/WAG/issues/143) · 2026-12-05

首版离线实现采用 **SQLite FTS5 加应用侧中文预分词**。它在本次合成对照中取得 91.30% Recall@10，具备单文件运行、日期重判及已验证的删除边界。保留 Meilisearch 作为召回对照。它在同一语料上达到 95.65%，比预分词 SQLite 高 4.35 个百分点，下一轮可用真实订阅语料判断这部分增益是否值得增加进程和运维成本。

## 对照方法

- 在同一台 WSL2 Ubuntu 主机顺序运行，每种输入配置使用三个新数据库或新索引。以固定 [48 篇合成文档和 24 条查询](../../fixtures/spec82-fts5-synthetic.json)比较，原定相关性标签和查询顺序保持一致。
- 运行版本为 Python 3.12.3、SQLite 3.45.1、Node 24.19.0 和 [Meilisearch 1.59.0](https://github.com/meilisearch/meilisearch/releases/tag/v1.59.0)。Meilisearch 使用独立回环命名空间和临时数据库，二进制 SHA-256 为 `12c6169aea785dca2b3d8ae75299e05a840c45cf385b5615e974c33da5f63e8b`。
- SQLite 两种输入配置沿用[现有 FTS5 实验](../spec82-fts5-experiment.md)，分别采用默认 `unicode61` 和汉字逐字、ASCII 按词的预分词，再用短语匹配和 BM25 排序。Meilisearch 搜索原始标题和正文，使用默认匹配、容错和排序。
- 两种后端复用同一份页面证据与来源字段。SQLite 在查询时重判日期，Meilisearch 在这次固定时钟实验中预先计算两种窗口的验证状态，并在 top 10 之前做结构化过滤。若后续接入 Meilisearch，需另外验证窗口滚动后的状态更新。
- Recall@10 和 MRR@10 按 23 条有参考结果的查询宏平均。负例 q24 单独检查，三个配置都返回空结果。

## 实测结果

| 配置 | Recall@10 | MRR@10 | 正例零命中 | 索引或数据库大小 |
| --- | ---: | ---: | ---: | ---: |
| SQLite FTS5 `unicode61` | 13.48% | 0.174 | 19 / 23 | 224 KiB |
| SQLite FTS5 预分词 | 91.30% | 1.000 | 0 / 23 | 244 KiB |
| Meilisearch 默认 | 95.65% | 1.000 | 0 / 23 | 392–400 KiB |

每种配置三次结果的排名均一致。Meilisearch 在 q08 和 q14 找回预分词 SQLite 漏掉的繁简或近义文档；两个后端仍都漏掉 q12 和 q13 的别名对应项。SQLite 默认分词在本组中文子串查询中表现不足。

strict 查询未返回非 `verified` 文档。保留期验收在到期边界删除 0 条，在边界后 1 毫秒删除固定过期样本 d48，未删除其他文档。SQLite 重开文件后排名一致；Meilisearch 重复入库和同 ID 更新后文档数保持不变。

Meilisearch 的回环 HTTP 查询每轮中位数为 1.40–2.04 ms，进程峰值 RSS 为 115–120 MiB。预分词 SQLite 的 SQL 查询每轮中位数为 0.15–0.20 ms，含启动 Node 子进程并重判证据的端到端中位数为 326–595 ms。Meilisearch 计时用的是入库阶段已计算的固定窗口状态，两组端到端计时不能直接作为后端延迟排名。SQLite 的同口径峰值内存尚未测量。

## 交付范围

本选型以合成语料为依据。接入真实订阅前，仍需核验正式来源、中文真实查询上的召回、目标主机资源、更新与 90 天清理恢复，以及现有日期安全门槛。

复验绑定仓库源码 `e9aa95304ba72447c23a6ff3b73254e8a30d26de` 和查询语料 SHA-256 `32e36fede4ab6b7239e17c0b677155e065a319237bf6e32d1d1156d41e6dc94b`。逐查询原始收据摘要如下。

| 文件 | SHA-256 |
| --- | --- |
| `sqlite-results.json` | `1166384666a859c25cf8895aab5c40334b2a2524f2e7dcbd01ea0cf9c4ab8141` |
| `meili-results.json` | `ca1e5283f95d6e680f7e24227c9ee91c191b29c4711537c7ade2c294149d5e2a` |
