# Cron Job Runner & GFlow Prefs

> 22 nodes

## Key Concepts

- **run_cron_job()** (26 connections) — `stock_pipeline/cron_runner.py`
- **.test_runner_dispatch_and_execution_for_all_methods_and_platforms()** (12 connections) — `tests/test_cron_scheduler.py`
- **run_scheduled_job.py** (12 connections) — `tools/run_scheduled_job.py`
- **format_schedule_summary()** (8 connections) — `stock_pipeline/cron_scheduler.py`
- **resolve_generation_dispatch()** (7 connections) — `stock_pipeline/cron_runner.py`
- **now_local_iso()** (7 connections) — `stock_pipeline/cron_scheduler.py`
- **get_cron_job()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **main()** (6 connections) — `tools/run_scheduled_job.py`
- **_default_subprocess_run()** (4 connections) — `stock_pipeline/cron_runner.py`
- **parse_args()** (4 connections) — `tools/run_scheduled_job.py`
- **resolve_target_platforms()** (4 connections) — `stock_pipeline/cron_runner.py`
- **Any** (3 connections)
- **Path** (3 connections)
- **log()** (2 connections) — `stock_pipeline/cron_runner.py`
- **format_weekdays_zh()** (2 connections) — `stock_pipeline/cron_scheduler.py`
- **CompletedProcess** (2 connections)
- **fake_lanes()** (1 connections) — `tests/test_cron_scheduler.py`
- **fake_preview()** (1 connections) — `tests/test_cron_scheduler.py`
- **Namespace** (1 connections)
- **Translate CronJob.generation_method into exact run_lanes routing parameters.** (1 connections) — `stock_pipeline/cron_runner.py`
- **Execute one scheduled CronJob end-to-end and persist its run log & summary.** (1 connections) — `stock_pipeline/cron_runner.py`
- **Cross-platform CLI entry point invoked by Windows Task Scheduler, macOS…** (1 connections) — `tools/run_scheduled_job.py`

## Relationships

- [Cron Job Schedule Persistence](Cron_Job_Schedule_Persistence.md) (15 shared connections)
- [Community 4](Community_4.md) (13 shared connections)
- [Linux Crontab Scheduler Backend](Linux_Crontab_Scheduler_Backend.md) (7 shared connections)
- [Windows Task Scheduler Backend](Windows_Task_Scheduler_Backend.md) (5 shared connections)
- [Community 1](Community_1.md) (5 shared connections)
- [OS Scheduler Backend Interface](OS_Scheduler_Backend_Interface.md) (2 shared connections)
- [Community 9](Community_9.md) (2 shared connections)
- [Community 96](Community_96.md) (2 shared connections)
- [Community 6](Community_6.md) (1 shared connections)
- [Community 70](Community_70.md) (1 shared connections)
- [Desktop Cron Scheduler Tab UI](Desktop_Cron_Scheduler_Tab_UI.md) (1 shared connections)

## Source Files

- `stock_pipeline/cron_runner.py`
- `stock_pipeline/cron_scheduler.py`
- `tests/test_cron_scheduler.py`
- `tools/run_scheduled_job.py`

## Audit Trail

- EXTRACTED: 78 (93%)
- INFERRED: 6 (7%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*