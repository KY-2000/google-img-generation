# 桌面端与调度

桌面端提供选题、图片执行、视频工作区、统计恢复和系统定时管理。图片计划由后台 Worker 执行，界面负责选择任务、显示进度和发送停止信号。

## 桌面运行路径

| 任务 | 入口 |
| --- | --- |
| 启动、图片队列预览、任务调度 | [stock_batch_manager.py](../../stock_batch_manager.py) 的 `main()`、`Desktop` 和 `worker()` |
| 选择云端或本地线路、合并预览、交付准备 | [manager_lanes.py](../../stock_pipeline/manager_lanes.py) 的 `preview_for_platforms()` 与 `run_lanes()` |
| 工作区同步、进程锁、浏览器会话 | [manager_runtime.py](../../stock_pipeline/manager_runtime.py) 的 `git_sync()`、`manager_lock()` 和会话检查 |
| 任务进度和产物展示 | [manager_progress.py](../../stock_pipeline/manager_progress.py) 和 [manager_gallery.py](../../stock_pipeline/manager_gallery.py) |
| 统计和恢复操作 | [manager_stats_tab.py](../../stock_pipeline/manager_stats_tab.py) → [manager_stats.py](../../stock_pipeline/manager_stats.py) |

图片任务预览记录候选、线路和选中资产，Worker 按运行设置执行同步和校验，再交给 `run_lanes()` 与 `run_manager()`。运行日志与报告位于 `output/stock_manager/runs/`。桌面上线与打包入口见 [build_stock_manager_app.py](../../tools/build_stock_manager_app.py) 和 [启动及打包手册](../ADOBE_STOCK_BATCH_MANAGER.md)。

## 系统定时任务

`CronSchedulerTab`（[manager_cron_tab.py](../../stock_pipeline/manager_cron_tab.py)）编辑 [cron_scheduler.py](../../stock_pipeline/cron_scheduler.py) 定义的 `CronJob`，保存在 `output/stock_manager/cron_jobs.json`。Windows Task Scheduler、macOS launchd、Linux crontab 使用各自后端注册任务，触发 [run_scheduled_job.py](../../tools/run_scheduled_job.py)。[cron_runner.py](../../stock_pipeline/cron_runner.py) 的 `run_cron_job()` 根据作业类型调用规划 CLI、图片线路与平台交付，日志和报告落在 `output/stock_manager/cron_runs/<job_id>/`。

另有 [install_daily_schedule.ps1](../../tools/install_daily_schedule.ps1) 与 [run_daily_stock_pipeline.ps1](../../tools/run_daily_stock_pipeline.ps1) 这组 Windows 命令行日程入口。改动调度或 Worker 时查看 [调度测试](../../tests/test_cron_scheduler.py) 和 [Batch Manager 测试](../../tests/test_batch_manager.py)。

### Mac GFlow Plan A

[调度入口](../../tools/gflow_plan_a.py) 供已配置 mac_daily_gflow 的 launchd 每分钟调用。现有任务若指向 output/stock_manager/gflow_plan_a.py，需将该脚本复制到对应路径，勿同时启动两个调度器。状态保存在同目录的 gflow_plan_a_state.json。单账号遇到 403 时按服务冷却截止时间等待，每批最多自动恢复两次。截止时间缺失时保持暂停。每批最后 12 分钟停止发起新任务，05:00 和 17:00 分别计数。测试见 tests/test_gflow_plan_a.py。
