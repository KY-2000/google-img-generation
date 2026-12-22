# 用量、成本与表现

CLI 模型使用量、API 成本和平台表现分别采集。它们各有入口和存储位置，查看统计前先选对应数据源。

| 问题 | 入口和数据流 |
| --- | --- |
| AGY / Codex 在本项目用了多少 | [cli_usage.py](../../stock_pipeline/cli_usage.py) 的 `CliUsageTracker` 从 CLI 输出提取用量，记录到 `output/usage/cli_usage.jsonl` 和任务报告。[run_monitored_cli.py](../../tools/run_monitored_cli.py) 可监测单次 CLI 调用，[cli_usage_report.py](../../tools/cli_usage_report.py) 读取并汇总项目台账，也支持读取本机 CLI 会话摘要 |
| 图片或元数据 API 的成本是多少 | [ai_usage.py](../../stock_pipeline/ai_usage.py) 的 `UsageLedger` 从供应商响应统计令牌和估算费用，写入 `output/usage/ai_usage.jsonl` 及命令级报告。 [reconcile_ai_costs.py](../../reconcile_ai_costs.py) 通过 [billing_reconciler.py](../../stock_pipeline/billing_reconciler.py) 用配置的 BigQuery 导出对账 |
| Adobe 资产本身表现如何 | [import_adobe_performance.py](../../tools/import_adobe_performance.py) 调用 [performance.py](../../stock_pipeline/performance.py)，将表现 CSV 按资产匹配写入 Registry。[manager_stats.py](../../stock_pipeline/manager_stats.py) 汇总资产和平台状态 |

变更用量口径、费用汇总或表现导入时，对照 [CLI 用量测试](../../tests/test_cli_usage.py)、[API 用量测试](../../tests/test_ai_usage.py)、[账单对账测试](../../tests/test_billing_reconciler.py) 与 [表现导入测试](../../tests/test_performance_import.py)。
