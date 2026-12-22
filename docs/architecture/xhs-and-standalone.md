# 小红书与独立工具

这组入口处理下载参考图或已有提示词，输出按会话组织的结果和 Adobe CSV。

| 任务 | 入口与数据流 |
| --- | --- |
| 保存小红书参考数据 | [xhs_download_playwright.mjs](../../tools/xhs_download_playwright.mjs) 下载图片和笔记 `metadata.json`，供后续反推流程使用 |
| 处理一个壁纸目录 | [xhs_wallpaper_workflow.py](../../xhs_wallpaper_workflow.py) 的 `run_xhs_workflow()` 读取下载素材，以 [反推模板](../../prompts/xhs_wallpaper_reverse_prompt_system_prompt.txt) 请求模型生成中文壁纸提示词，然后调用 `main.py` 的生成工作流。会话也记录来源元数据和运行日志 |
| 按目录批量处理壁纸 | [xhs_wallpaper_batch_workflow.py](../../xhs_wallpaper_batch_workflow.py) 的 `run_batch()` 逐目录复用单目录流程，汇集成品并重写合并 CSV 的媒体文件名。配置允许继续调用通用 Adobe 草稿上传 |
| 直接从自备提示词生成图片 | [main.py](../../main.py) 是独立 CLI，同时提供生成和元数据辅助函数；[compare_metadata_models.py](../../compare_metadata_models.py) 和 [remove_background_only.py](../../remove_background_only.py) 提供独立对比与后处理入口 |

这些会话以输出目录和 CSV 为交接边界。要走 AST 队列、SQLite 和 Batch Manager，查 [图片生产入口](image-production.md)。小红书参数见 [中文使用说明](../../README_zh.md)，行为测试见 [单目录测试](../../tests/test_xhs_wallpaper_workflow.py)、[批量测试](../../tests/test_xhs_wallpaper_batch_workflow.py) 和 [下载测试](../../tests/xhs_download_playwright.test.mjs)。
