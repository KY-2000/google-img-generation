# OS Scheduler Backend Interface

> 24 nodes

## Key Concepts

- **Path** (29 connections)
- **BaseOSchedulerBackend** (13 connections) — `stock_pipeline/cron_scheduler.py`
- **MacOSLaunchdBackend** (12 connections) — `stock_pipeline/cron_scheduler.py`
- **get_os_scheduler_backend()** (11 connections) — `stock_pipeline/cron_scheduler.py`
- **build_macos_plist_dict()** (10 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_job()** (10 connections) — `stock_pipeline/cron_scheduler.py`
- **.test_macos_launchd_backend_plist_and_lifecycle()** (10 connections) — `tests/test_cron_scheduler.py`
- **resolve_python_executable()** (8 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_all_jobs()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **.remove_job()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **.plist_path()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **.__init__()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **.list_installed_statuses()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_job()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **._bootout()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **.__init__()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **.list_installed_statuses()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **.remove_job()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **macos_agent_label()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **.__init__()** (3 connections) — `tests/test_cron_scheduler.py`
- **RunCmdFn** (3 connections)
- **.test_backend_factory_selects_correct_os_engine()** (2 connections) — `tests/test_cron_scheduler.py`
- **Resolve the project's venv Python on Windows/macOS/Linux, falling back to…** (1 connections) — `stock_pipeline/cron_scheduler.py`
- **Build macOS launchd LaunchAgent plist dict with native multi-time…** (1 connections) — `stock_pipeline/cron_scheduler.py`

## Relationships

- [Linux Crontab Scheduler Backend](Linux_Crontab_Scheduler_Backend.md) (16 shared connections)
- [Cron Job Schedule Persistence](Cron_Job_Schedule_Persistence.md) (15 shared connections)
- [Windows Task Scheduler Backend](Windows_Task_Scheduler_Backend.md) (15 shared connections)
- [Desktop Cron Scheduler Tab UI](Desktop_Cron_Scheduler_Tab_UI.md) (3 shared connections)
- [Community 96](Community_96.md) (3 shared connections)
- [Cron Job Runner & GFlow Prefs](Cron_Job_Runner_&_GFlow_Prefs.md) (2 shared connections)
- [Community 4](Community_4.md) (1 shared connections)
- [Cron Scheduler GUI CRUD Tests](Cron_Scheduler_GUI_CRUD_Tests.md) (1 shared connections)

## Source Files

- `stock_pipeline/cron_scheduler.py`
- `tests/test_cron_scheduler.py`

## Audit Trail

- EXTRACTED: 99 (92%)
- INFERRED: 9 (8%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*