# 图片生产与元数据

把通过契约检查的生产队列变成带 AST ID、质检结果和平台元数据的图片资产。

## 入口

- [run_stock_pipeline.py](../../run_stock_pipeline.py) 是带队列参数的生产 CLI，负责构建生成与元数据后端，调用 `StockPipeline.run_queue()`，并按参数暂存或上传 Adobe 草稿。
- 桌面与定时作业先走 [manager_lanes.py](../../stock_pipeline/manager_lanes.py)，由 [batch_manager.py](../../stock_pipeline/batch_manager.py) 组织队列、并发、进度和交付。两条路径共用 [orchestrator.py](../../stock_pipeline/orchestrator.py) 中的 `StockPipeline`。
- [pipeline.py](../../stock_pipeline/pipeline.py) 提供单资产及批量调用的 Python 包装。根目录 [main.py](../../main.py) 的独立会话见 [小红书与独立工具](xhs-and-standalone.md)。

## 数据流

1. 队列与 AST ID 登记到 [Registry](../../stock_pipeline/registry.py)，[prompt_builder.py](../../stock_pipeline/prompt_builder.py) 由队列字段和模板产出实际提示词。生产规则中的负向内容在这一层拼入单一提示词字符串。
2. [image_generator.py](../../stock_pipeline/image_generator.py) 封装图片生成调用，[gflow_image.py](../../stock_pipeline/gflow_image.py) 管理 Flow CLI、模型适配与节奏。桌面的本地测试和 MiniMax H3 路线复用 [local_image_test.py](../../stock_pipeline/local_image_test.py)。Flow、Vertex 与本地回退取决于入口和配置，纯 Flow 模式关闭付费 Vertex 回退。
3. 原图保存在 `output/assets/<AST ID>/`。 [image_qc.py](../../stock_pipeline/image_qc.py) 检查媒体并记录 `qc.json`。失败可停在 `IMAGE_QC_FAILED`，供 [恢复流程](state-and-recovery.md) 定位。
4. [metadata_generator.py](../../stock_pipeline/metadata_generator.py) 和 [cli_metadata.py](../../stock_pipeline/cli_metadata.py) 负责 API 或 CLI 生成。[metadata_validator.py](../../stock_pipeline/metadata_validator.py) 按 [Metadata schema](../../schemas/metadata.schema.json) 及业务约束校验，通过后写入 `metadata.json` 和 Registry，失败可停在 `METADATA_QC_FAILED`。
5. 可交付资产进入 `READY_TO_STAGE`。[staging.py](../../stock_pipeline/staging.py) 按批次复制媒体、用 [adobe_csv.py](../../stock_pipeline/adobe_csv.py) 写 CSV、生成 Manifest，再登记 `READY_TO_UPLOAD`。桌面也可汇集多队列准备平台交付，见 [平台交付](marketplace-delivery.md)。

改动校验、回退或重复执行时，从 [流水线测试](../../tests/test_stock_pipeline.py)、[CLI 测试](../../tests/test_run_stock_pipeline.py) 和 [Flow 配置测试](../../tests/test_gflow_profiles.py) 入手。
