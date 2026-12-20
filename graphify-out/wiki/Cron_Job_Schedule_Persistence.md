# Cron Job Schedule Persistence

> 19 nodes

## Key Concepts

- **CronJob** (43 connections) — `stock_pipeline/cron_scheduler.py`
- **manager_cron_tab.py** (23 connections) — `stock_pipeline/manager_cron_tab.py`
- **load_cron_jobs()** (19 connections) — `stock_pipeline/cron_scheduler.py`
- **upsert_cron_job()** (13 connections) — `stock_pipeline/cron_scheduler.py`
- **delete_cron_job()** (9 connections) — `stock_pipeline/cron_scheduler.py`
- **compute_next_run()** (8 connections) — `stock_pipeline/cron_scheduler.py`
- **save_cron_jobs()** (8 connections) — `stock_pipeline/cron_scheduler.py`
- **Any** (8 connections)
- **update_cron_job_run_state()** (7 connections) — `stock_pipeline/cron_scheduler.py`
- **.from_dict()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **.test_compute_next_run_multiple_times_and_weekdays()** (5 connections) — `tests/test_cron_scheduler.py`
- **.test_crud_json_store_roundtrip()** (5 connections) — `tests/test_cron_scheduler.py`
- **.sync_job()** (5 connections) — `tests/test_cron_scheduler.py`
- **.to_dict()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **_reverse_map()** (2 connections) — `stock_pipeline/manager_cron_tab.py`
- **.includes_generation()** (1 connections) — `stock_pipeline/cron_scheduler.py`
- **.includes_research()** (1 connections) — `stock_pipeline/cron_scheduler.py`
- **Compute the next scheduled local datetime for an enabled job.** (1 connections) — `stock_pipeline/cron_scheduler.py`
- **Cross-platform Tkinter Cron Job Scheduler tab for the Adobe Stock Batch Manager…** (1 connections) — `stock_pipeline/manager_cron_tab.py`

## Relationships

- [Windows Task Scheduler Backend](Windows_Task_Scheduler_Backend.md) (16 shared connections)
- [OS Scheduler Backend Interface](OS_Scheduler_Backend_Interface.md) (15 shared connections)
- [Linux Crontab Scheduler Backend](Linux_Crontab_Scheduler_Backend.md) (15 shared connections)
- [Cron Job Runner & GFlow Prefs](Cron_Job_Runner_&_GFlow_Prefs.md) (15 shared connections)
- [Desktop Cron Scheduler Tab UI](Desktop_Cron_Scheduler_Tab_UI.md) (13 shared connections)
- [Community 96](Community_96.md) (6 shared connections)
- [Community 4](Community_4.md) (3 shared connections)
- [Cron Scheduler GUI CRUD Tests](Cron_Scheduler_GUI_CRUD_Tests.md) (3 shared connections)
- [Community 1](Community_1.md) (3 shared connections)
- [Community 9](Community_9.md) (3 shared connections)
- [Community 70](Community_70.md) (1 shared connections)
- [Community 85](Community_85.md) (1 shared connections)

## Source Files

- `stock_pipeline/cron_scheduler.py`
- `stock_pipeline/manager_cron_tab.py`
- `tests/test_cron_scheduler.py`

## Audit Trail

- EXTRACTED: 122 (93%)
- INFERRED: 9 (7%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*