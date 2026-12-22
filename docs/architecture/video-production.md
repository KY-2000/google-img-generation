# 视频生产

视频由 `videos` 队列驱动，包含每条片段的提示词及可选首帧、尾帧和参考图。输入样例见 [video_queue.example.json](../../queues/video/video_queue.example.json)。

1. [manager_video.py](../../stock_pipeline/manager_video.py) 的 `VideoManagerTab` 负责队列、选片、绑定素材、认证状态和上传设置。桌面生产入口是 `execute_video_queue_run()`，[generate_stock_videos.py](../../tools/generate_stock_videos.py) 则提供独立 CLI 和共用的 `run_video_queue()`。Planner 可先产生视频队列，见 [选题页](planning-and-queues.md)。
2. Runner 解析相对媒体路径并按模型要求验证输入，调用 [gflow_video.py](../../stock_pipeline/gflow_video.py) 对接 Google Flow。 [video_qc.py](../../stock_pipeline/video_qc.py) 使用 FFmpeg 和 ffprobe 做音轨处理与技术检查。
3. 对通过质检的片段生成或复用元数据，再在默认 `output/stock_videos/<run_id>/adobe_upload/` 写入可交付 MP4、`adobe_stock_video_metadata.csv` 和 `batch_manifest.json`。Runner 可按参数继续上传 Adobe 草稿，桌面也提供独立上传暂存成品的入口。

视频运行定位优先查该队列的输出目录、片段文件和批次 Manifest。图片资产的 SQLite 状态路径见 [状态与恢复](state-and-recovery.md)。改动媒体绑定、Flow 参数或质检时，从 [视频测试](../../tests/test_gflow_video.py) 入手。
