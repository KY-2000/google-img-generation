# 状态、认领与恢复

定位重复生成、AST 冲突、遗失文件、停在中间状态或草稿已保存但本地漏记的问题时，先区分队列身份、跨设备所有权、单资产状态和平台证据。

| 对象 | 存放位置与负责模块 |
| --- | --- |
| 队列内容与身份 | `queues/incoming/`；[manager_queues.py](../../stock_pipeline/manager_queues.py) 计算指纹并识别重复队列，管理器另存处理状态 |
| 单资产、候选映射、批次及本地队列状态 | 默认 `data/stock_pipeline.sqlite`；[registry.py](../../stock_pipeline/registry.py) 管理事务以及资产状态转换 |
| 跨设备认领 | Git 远端 `stock-queue-claims-v1` 分支中的 `claims.json`；[queue_claims.py](../../stock_pipeline/queue_claims.py) 读写，SQLite 保存本机安装身份及恢复所需的关联 key |
| 已生成文件 | `output/assets/<AST ID>/`；Registry 持有文件路径，恢复时还会检查本地文件是否存在 |
| 平台确认 | Adobe 管理器回执与 Dreamstime 上传状态见 [平台交付](marketplace-delivery.md) |

## AST ID 和认领

[queue_ids.py](../../stock_pipeline/queue_ids.py) 接受全量有效 ID 或全量缺 ID 的图片队列。混合格式会失败。自动分配由 SQLite 事务及本地已知 ID 约束，原子写回队列。显式历史 ID 保留原值。[asset_ranges.py](../../stock_pipeline/asset_ranges.py) 给 macOS、Windows 和其他系统分配不重叠的七位自动 ID 区间。同系统设备间仍需依赖队列认领来协调同一队列的生产。

新图片生产在提交生成前检查所有权。队列认领键由资产内容计算，忽略机器分配的 ID、研究字段和顺序，另有以 `run_id` 为依据的锁键。成功的远端快进更新决定所有权。认领被其他设备占用时，Batch Manager 标记 `CLAIMED_ELSEWHERE`。权限、网络或账本异常会阻止此次生成。桌面的纯上传项和直接 CLI 的 dry-run 或跳过生成模式走各自的相应分支。

## 单资产状态与恢复

常见图片路径为 `QUEUED → PROMPT_READY → IMAGE_GENERATING → IMAGE_READY → METADATA_PENDING → METADATA_READY → READY_TO_STAGE → STAGED → READY_TO_UPLOAD`。成功确认 Adobe 草稿后可进入 `UPLOADED_DRAFT`。质检或执行失败有各自状态，部分步骤可重试或复用现有文件。

[manager_stats.py](../../stock_pipeline/manager_stats.py) 的 `run_recovery()` 从 Registry、文件和所选恢复任务决定重跑哪个阶段。需要重新生成图片的恢复分支调用 `QueueClaims.recover()`。若草稿已保存而本地状态未更新，从 [Adobe 回执对账](marketplace-delivery.md#平台确认与恢复) 开始核查。

关键测试涵盖 [AST 分配](../../tests/test_queue_ids.py)、[跨设备认领](../../tests/test_queue_claims.py)、[管理器恢复](../../tests/test_manager_stats.py) 和 [流水线状态](../../tests/test_stock_pipeline.py)。
