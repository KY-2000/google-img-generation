# 选题与队列

负责把研究线索、主题偏好或现有 Finder 候选转为生产队列。这里的产物是供后续审核和执行的 JSON。

## 入口与分工

| 任务 | 入口与实现 |
| --- | --- |
| 从桌面规划、编辑与移交 | [manager_planner.py](../../stock_pipeline/manager_planner.py) 的 `PlannerTab` |
| 从命令行规划图片或视频 | [plan_stock_queue.py](../../tools/plan_stock_queue.py) → [queue_planner.py](../../stock_pipeline/queue_planner.py) 的 `plan_stock_queue()` |
| 收集趋势、选择风格和动作 | [fetch_google_trends.py](../../tools/fetch_google_trends.py)、[google_trends.py](../../stock_pipeline/google_trends.py)、[creative_catalogs.py](../../stock_pipeline/creative_catalogs.py)，读取 [visual_styles.json](../../config/visual_styles.json)、[camera_motions.json](../../config/camera_motions.json) 和 [规则 Skill](../../.agents/skills/stock-2d-json-rules/SKILL.md) |
| 转换外部 Finder 候选 | [convert_candidates_to_queue.py](../../tools/convert_candidates_to_queue.py) → [candidate_import.py](../../stock_pipeline/candidate_import.py) 和 [candidate_conversion.py](../../stock_pipeline/candidate_conversion.py) |

## 数据流

1. Planner 组合选题输入、可选趋势、模板、风格和历史去重信息，再调用配置的 AGY 或 Codex CLI。模型和额度相关的选择见 `queue_planner.py`、[cli_models.py](../../stock_pipeline/cli_models.py) 和 [用量页](usage-and-performance.md)。
2. 图片生产文件是包含 `run_id` 和 `assets` 的对象。Finder 输入是候选数组，由独立的 [Finder schema](../../schemas/finder_candidates.schema.json) 校验，转换后才进入 [Topic Queue schema](../../schemas/topic_queue.schema.json)。
3. Batch Manager 由 [manager_queues.py](../../stock_pipeline/manager_queues.py) 发现 `queues/incoming/` 中的候选和生产队列，检查 schema、运行身份和重复项。全缺 AST ID 的生产文件可用临时 ID 校验，正式分配由 [queue_ids.py](../../stock_pipeline/queue_ids.py) 在生产准备阶段完成。详见 [状态与认领](state-and-recovery.md)。
4. 视频规划输出含 `videos` 的队列。桌面视频页和独立视频 CLI 消费它，格式和素材绑定见 [视频生产](video-production.md)。

涉及生产队列的风格和提示词约束见 [AGENTS.md](../../AGENTS.md)。改动规划、去重或兼容性时，从 [规划测试](../../tests/test_queue_planner.py)、[候选转换测试](../../tests/test_convert_candidates_to_queue.py) 和 [Skill 规则测试](../../tests/test_skill_rules.py) 入手。

Codex CLI 兜底使用单独的严格 JSON Schema，递归关闭对象的额外字段并列出全部必填属性。失败时优先提取结构化错误，定时任务保留异常末尾。测试见 tests/test_queue_planner.py。
