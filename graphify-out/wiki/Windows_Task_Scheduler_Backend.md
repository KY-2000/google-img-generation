# Windows Task Scheduler Backend

> 16 nodes

## Key Concepts

- **WindowsTaskSchedulerBackend** (11 connections) — `stock_pipeline/cron_scheduler.py`
- **build_windows_register_script()** (10 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_job()** (9 connections) — `stock_pipeline/cron_scheduler.py`
- **windows_task_name()** (8 connections) — `stock_pipeline/cron_scheduler.py`
- **.test_windows_backend_multi_trigger_daily_and_weekly()** (7 connections) — `tests/test_cron_scheduler.py`
- **._run_ps()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **.remove_job()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **.list_installed_statuses()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **fake_run()** (5 connections) — `tests/test_cron_scheduler.py`
- **build_windows_unregister_script()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **_ps_single_quote()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **_default_run_cmd()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **build_windows_list_script()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **_ps_encoded_command()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **CompletedProcess** (2 connections)
- **Build PowerShell script to register a multi-trigger Windows Scheduled Task for…** (1 connections) — `stock_pipeline/cron_scheduler.py`

## Relationships

- [OS Scheduler Backend Interface](OS_Scheduler_Backend_Interface.md) (15 shared connections)
- [Community 32](Community_32.md) (14 shared connections)
- [Cron Scheduler GUI CRUD Tests](Cron_Scheduler_GUI_CRUD_Tests.md) (1 shared connections)
- [Community 52](Community_52.md) (1 shared connections)
- [Community 6](Community_6.md) (1 shared connections)
- [Community 110](Community_110.md) (1 shared connections)

## Source Files

- `stock_pipeline/cron_scheduler.py`
- `tests/test_cron_scheduler.py`

## Audit Trail

- EXTRACTED: 53 (88%)
- INFERRED: 7 (12%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*