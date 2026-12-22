# 仓库架构索引

本仓库把选题或现有素材转成可交付的图片、视频和平台元数据。主要入口是 Python 桌面端和 CLI，Node.js / Playwright 负责浏览器交互，SQLite 和本地文件保存作业状态。Windows、macOS 和 Linux 的定时任务由对应的系统调度器触发。

先用下表定位当前任务，只读相关页面。要修改实现时，从页面中的入口和测试链接开始。需要追查具体调用链时，按 [Graphify 使用说明](../GRAPHIFY_ARCHITECTURE.md) 查询符号。

| 任务 | 先读 |
| --- | --- |
| 改选题、风格、趋势、Finder 格式或去重规则 | [选题与队列](planning-and-queues.md) |
| 改图片生成、模型回退、Prompt、质检或元数据 | [图片生产与元数据](image-production.md) |
| 查 AST ID、跨设备重复生成、SQLite 状态或断点恢复 | [状态、认领与恢复](state-and-recovery.md) |
| 改桌面页面、任务队列、运行线路或定时调度 | [桌面端与调度](desktop-and-scheduling.md) |
| 改 Adobe 草稿、Dreamstime、回执或拒稿转投 | [平台交付](marketplace-delivery.md) |
| 改视频队列、首尾帧、技术质检或视频 CSV | [视频生产](video-production.md) |
| 改小红书下载、反推壁纸或旧版单提示词 CLI | [小红书与独立工具](xhs-and-standalone.md) |
| 查调用额度、API 成本或 Adobe 表现数据 | [用量、成本与表现](usage-and-performance.md) |

## 系统总图

箭头表示数据交接或执行委托。中括号内的路径给出共享产物，具体写入条件见模块页。

```mermaid
flowchart TD
    desktop["桌面 Batch Manager"]
    scheduler["系统调度器与定时任务 Runner"]
    planning["选题规划 / Finder 转换"]
    trends["Google Trends / 风格和提示词配置"]
    queues["图片生产队列和 Finder 候选"]
    batch["图片编排 / 桌面 Worker / 生产 CLI"]
    engine["StockPipeline / 图片生成 / QC / 元数据"]
    claims[("Git 认领分支")]
    registry[("本地 SQLite / data/stock_pipeline.sqlite")]
    stills["图片与 metadata.json / output/assets"]
    videoq["视频队列与绑定素材"]
    video["视频 Runner / Flow / FFmpeg"]
    videostage["视频暂存 / MP4 / CSV / Manifest"]
    xhs["小红书下载与反推 / 单提示词 CLI"]
    legacy["独立会话图片与 Adobe CSV"]
    adobe["Adobe 草稿交付 / Playwright"]
    dream["Dreamstime 交付 / FTP 和历史核对"]
    rejections["Adobe 拒稿转投"]
    usage["用量和成本台账"]

    trends --> planning
    desktop --> planning
    scheduler --> planning
    planning --> queues
    queues --> batch
    desktop --> batch
    scheduler --> batch
    batch -->|生成前认领| claims
    batch --> engine
    engine -->|读写资产状态| registry
    engine --> stills
    stills -->|图片暂存与 CSV| adobe
    stills --> dream
    adobe -->|管理器回执对账| registry
    adobe -->|拒稿记录| rejections
    stills -->|本地素材匹配| rejections
    rejections --> dream
    planning -->|视频规划| videoq
    desktop --> video
    videoq --> video
    video --> videostage
    videostage -->|可选草稿上传| adobe
    xhs --> legacy
    legacy -->|可选批量草稿上传| adobe
    planning --> usage
    engine --> usage
```

## 目录与资料

- [stock_pipeline/](../../stock_pipeline/) 是 Python 生产与运行管理代码，[tools/](../../tools/) 是独立 CLI、平台适配和打包脚本。
- [schemas/](../../schemas/)、[config/](../../config/)、[prompts/](../../prompts/) 定义输入契约、可执行配置与提示词模板。[queues/](../../queues/) 保存业务输入，[tests/](../../tests/) 记录可离线验证的行为。
- [桌面操作手册](../ADOBE_STOCK_BATCH_MANAGER.md)、[生产流水线说明](../STOCK_ICON_PIPELINE_V1.md) 和 [中文使用说明](../../README_zh.md) 提供操作步骤和环境配置。
- 本组文档以代码和测试为准。Graphify 报告记录的构建提交为 `c356cb20`，本次按 `44a00cf` 的生产源码复核跨模块调用。图谱排除队列数据，部分脚本没有提取到符号，涉及文件格式、子进程和平台交付的关系以实际入口为准。 [Graphify 扫描报告](../../graphify-out/GRAPH_REPORT.md)
- 修改入口、契约、状态文件或跨模块数据交接时，同步更新对应页面和本索引。
