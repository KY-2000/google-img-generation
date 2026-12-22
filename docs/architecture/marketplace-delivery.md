# 平台交付

将准备完成的媒体和元数据变成 Adobe 草稿或 Dreamstime 交付记录。平台交付状态按各自证据确认。

| 路径 | 入口和数据交接 |
| --- | --- |
| Adobe 图片生产 CLI | [staging.py](../../stock_pipeline/staging.py) 产出批次媒体、`adobe_stock_metadata.csv` 和 `batch_manifest.json`。[adobe_uploader.py](../../stock_pipeline/adobe_uploader.py) 封装上传调用，[adobe_upload_playwright.mjs](../../tools/adobe_upload_playwright.mjs) 执行通用的浏览器草稿流程 |
| Adobe 桌面批量 | [managed_adobe.py](../../stock_pipeline/managed_adobe.py) 汇集 Registry 资产和本地元数据，在 `output/adobe_batches/BATCH_COMBINED_*/` 生成联合批次。 [adobe_managed_upload.mjs](../../tools/adobe_managed_upload.mjs) 与 [adobe_draft_adapter.mjs](../../tools/adobe_draft_adapter.mjs) 执行和确认草稿保存 |
| Dreamstime | [managed_dreamstime.py](../../stock_pipeline/managed_dreamstime.py) 准备图片和 CSV，协调 FTP 与上传历史核对。[dreamstime_upload_history.mjs](../../tools/dreamstime_upload_history.mjs) 读取平台历史，本机状态保存在 `output/stock_manager/dreamstime_uploads.json` |
| Adobe 拒稿转 Dreamstime | [managed_rejections.py](../../stock_pipeline/managed_rejections.py) 或 [process_adobe_rejections_to_dreamstime.py](../../tools/process_adobe_rejections_to_dreamstime.py) 进入。[adobe_rejected_dreamstime_playwright.mjs](../../tools/adobe_rejected_dreamstime_playwright.mjs) 获取拒稿记录，[dreamstime_rejections.py](../../stock_pipeline/dreamstime_rejections.py) 按 AST ID 匹配本地图片、准备 Manifest 和交付资料 |

## 平台确认与恢复

Adobe 管理器保存草稿后先写 `output/stock_manager/adobe_receipts/` 下的回执，再由 `reconcile_receipts()` 按批次 Manifest 核对并补记 Registry。草稿状态表示保存到平台草稿。Dreamstime 分别记录媒体上传与 CSV 处理进度，并用平台历史确认。已有 FTP 文件的元数据可由 [prepare_dreamstime_csv.py](../../tools/prepare_dreamstime_csv.py) 单独准备。

视频走 [自己的暂存目录](video-production.md)，小红书批量走 [独立会话合并](xhs-and-standalone.md)，两者都能进入 Adobe 草稿交付。运行操作见 [Batch Manager 手册](../ADOBE_STOCK_BATCH_MANAGER.md)，变更验证见 [Adobe 管理上传测试](../../tests/adobe_managed_upload.test.mjs) 和 [拒稿测试](../../tests/test_dreamstime_rejections.py)。
