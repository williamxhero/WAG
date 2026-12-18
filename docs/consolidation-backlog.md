# 分支收拢后的继续工作

合并历史是为了保留工作，不等于测试通过、候选获批或生产发布。下列事项不因分支删除而关闭。

| 原工作与恢复入口 | 剩余要求 |
| --- | --- |
| WAG #119 / PR #126，`50ee77c`（含 `f8ee7de`、`59769ad`）；旧观察链及另一份 RRF 历史 `daacdea` | 保留诊断、fixture 和离线模型。Windows EBUSY 根因未证实；不启用历史 Windows CI，不把历史失败改为通过。#122/#125 的主干内容之前已选择集成。 |
| #82 / #128，T0.2 `c64b469` | 设计和 50 个查询不是基线结果。旧直连 runner 没有共享保护，不作为可执行入口。只有保护接线、请求上限、停止条件和费用授权齐备才能采样。 |
| #158 / #164、fork PR #15 与 WAG PR #321 | 当前候选的 Python 3.12 安装态和精确 CI 已有成功收据。原 held manifest `5ed4c7ef…` 的 canonical bytes、registry digest 与 artifact projection 重算通过，但其 `module_root` 以 fork commit 命名 artifacts 子目录。更正提案 `4c14de45…` 仅改为 `<artifact_digest>` 子目录，原件保持不变。WAG PR #323 已合入 `722ea3e5`，候选及 merged-head 的 test / SPEC103 installed-native CI 均通过，发布预检与 CLI 现会拒绝错误路径。2026-12-18 已向 #164 提交固定摘要的正式审阅请求 `7835954702`，请求尚未获批；PR #15 与精确拟合并 CI-only PR #16 均未合并 fork 主干。最新只读目标核验显示 artifacts 目录为空，现役服务没有 manifest 绑定或补充组。仍需维护者审批、目标安装身份核验、获准账本写者及依 SPEC103 单独批准的生产生命周期。保留 `operator_hold`。 |
| #107 / #151–#155，WAG PR #156 `075f7f4` | 历史 CI 红灯；接入唯一 A、离线就绪检查不得探测公网、unknown 不报 passed、拒绝优先且 ingress 只消耗一次，再独立回放。不要发布本地 stand-in 或当作已通过。 |
| #108、#49/#60/#74、#121 | C 的迁移/上线和真实供给质量分别验收；`week` 冻结单独决定。 |

备份不是运行入口。不要执行旧 loop、提交本地凭证、运行状态或批量暂存目录缺失造成的删除。
