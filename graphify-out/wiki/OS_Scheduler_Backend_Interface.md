# OS Scheduler Backend Interface

> 41 nodes

## Key Concepts

- **Path** (29 connections)
- **.validate()** (20 connections) — `stock_pipeline/cron_scheduler.py`
- **CronSchedulerUnitTests** (14 connections) — `tests/test_cron_scheduler.py`
- **BaseOSchedulerBackend** (13 connections) — `stock_pipeline/cron_scheduler.py`
- **LinuxCrontabBackend** (12 connections) — `stock_pipeline/cron_scheduler.py`
- **MacOSLaunchdBackend** (12 connections) — `stock_pipeline/cron_scheduler.py`
- **get_os_scheduler_backend()** (11 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_all_jobs()** (11 connections) — `stock_pipeline/cron_scheduler.py`
- **build_macos_plist_dict()** (10 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_job()** (10 connections) — `stock_pipeline/cron_scheduler.py`
- **.test_linux_crontab_backend_preserves_existing_lines()** (10 connections) — `tests/test_cron_scheduler.py`
- **.test_macos_launchd_backend_plist_and_lifecycle()** (10 connections) — `tests/test_cron_scheduler.py`
- **build_linux_cron_lines()** (8 connections) — `stock_pipeline/cron_scheduler.py`
- **resolve_python_executable()** (8 connections) — `stock_pipeline/cron_scheduler.py`
- **Any** (8 connections)
- **_write_json_atomic()** (7 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_all_jobs()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **.remove_job()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **.plist_path()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **.list_installed_statuses()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_job()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **merge_linux_crontab()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **.__init__()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **.list_installed_statuses()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_job()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- *... and 16 more nodes in this community*

## Relationships

- [Community 32](Community_32.md) (49 shared connections)
- [Windows Task Scheduler Backend](Windows_Task_Scheduler_Backend.md) (15 shared connections)
- [Desktop Cron Scheduler Tab UI](Desktop_Cron_Scheduler_Tab_UI.md) (7 shared connections)
- [Community 110](Community_110.md) (6 shared connections)
- [Cron Scheduler GUI CRUD Tests](Cron_Scheduler_GUI_CRUD_Tests.md) (2 shared connections)
- [Creative Style & Motion Catalogs](Creative_Style_&_Motion_Catalogs.md) (1 shared connections)
- [Community 5](Community_5.md) (1 shared connections)
- [Community 17](Community_17.md) (1 shared connections)
- [Community 52](Community_52.md) (1 shared connections)
- [Community 57](Community_57.md) (1 shared connections)

## Source Files

- `stock_pipeline/cron_scheduler.py`
- `tests/test_cron_scheduler.py`

## Audit Trail

- EXTRACTED: 155 (86%)
- INFERRED: 26 (14%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*