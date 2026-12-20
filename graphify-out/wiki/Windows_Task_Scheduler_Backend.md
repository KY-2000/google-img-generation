# Windows Task Scheduler Backend

> 22 nodes

## Key Concepts

- **cron_scheduler.py** (54 connections) — `stock_pipeline/cron_scheduler.py`
- **WindowsTaskSchedulerBackend** (11 connections) — `stock_pipeline/cron_scheduler.py`
- **build_windows_register_script()** (10 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_job()** (9 connections) — `stock_pipeline/cron_scheduler.py`
- **windows_task_name()** (8 connections) — `stock_pipeline/cron_scheduler.py`
- **_write_json_atomic()** (7 connections) — `stock_pipeline/cron_scheduler.py`
- **.test_windows_backend_multi_trigger_daily_and_weekly()** (7 connections) — `tests/test_cron_scheduler.py`
- **._run_ps()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **.remove_job()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **.list_installed_statuses()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **fake_run()** (5 connections) — `tests/test_cron_scheduler.py`
- **build_windows_unregister_script()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **format_next_run_zh()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **_ps_single_quote()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **plistlib** (4 connections)
- **_default_run_cmd()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **build_windows_list_script()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **_ps_encoded_command()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **datetime** (3 connections)
- **CompletedProcess** (2 connections)
- **Cross-platform Cron Job store & OS scheduler sync (Windows Task Scheduler,…** (1 connections) — `stock_pipeline/cron_scheduler.py`
- **Build PowerShell script to register a multi-trigger Windows Scheduled Task for…** (1 connections) — `stock_pipeline/cron_scheduler.py`

## Relationships

- [Cron Job Schedule Persistence](Cron_Job_Schedule_Persistence.md) (16 shared connections)
- [OS Scheduler Backend Interface](OS_Scheduler_Backend_Interface.md) (15 shared connections)
- [Linux Crontab Scheduler Backend](Linux_Crontab_Scheduler_Backend.md) (12 shared connections)
- [Community 1](Community_1.md) (12 shared connections)
- [Community 96](Community_96.md) (6 shared connections)
- [Cron Job Runner & GFlow Prefs](Cron_Job_Runner_&_GFlow_Prefs.md) (5 shared connections)
- [Community 24](Community_24.md) (4 shared connections)
- [Community 9](Community_9.md) (3 shared connections)
- [Community 6](Community_6.md) (2 shared connections)
- [Cron Scheduler GUI CRUD Tests](Cron_Scheduler_GUI_CRUD_Tests.md) (1 shared connections)
- [Desktop Cron Scheduler Tab UI](Desktop_Cron_Scheduler_Tab_UI.md) (1 shared connections)
- [Community 4](Community_4.md) (1 shared connections)

## Source Files

- `stock_pipeline/cron_scheduler.py`
- `tests/test_cron_scheduler.py`

## Audit Trail

- EXTRACTED: 112 (94%)
- INFERRED: 7 (6%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*