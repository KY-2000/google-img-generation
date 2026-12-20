# Linux Crontab Scheduler Backend

> 19 nodes

## Key Concepts

- **test_cron_scheduler.py** (36 connections) — `tests/test_cron_scheduler.py`
- **CronSchedulerUnitTests** (13 connections) — `tests/test_cron_scheduler.py`
- **LinuxCrontabBackend** (12 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_all_jobs()** (11 connections) — `stock_pipeline/cron_scheduler.py`
- **.test_linux_crontab_backend_preserves_existing_lines()** (10 connections) — `tests/test_cron_scheduler.py`
- **_completed()** (8 connections) — `tests/test_cron_scheduler.py`
- **build_linux_cron_lines()** (8 connections) — `stock_pipeline/cron_scheduler.py`
- **.list_installed_statuses()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **.sync_job()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **merge_linux_crontab()** (5 connections) — `stock_pipeline/cron_scheduler.py`
- **.remove_job()** (4 connections) — `stock_pipeline/cron_scheduler.py`
- **._read_crontab()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **._write_crontab()** (2 connections) — `stock_pipeline/cron_scheduler.py`
- **fake_run()** (2 connections) — `tests/test_cron_scheduler.py`
- **fake_run()** (2 connections) — `tests/test_cron_scheduler.py`
- **fake_subproc()** (2 connections) — `tests/test_cron_scheduler.py`
- **CompletedProcess** (1 connections)
- **Build crontab entries for a single CronJob (one line per daily time slot).** (1 connections) — `stock_pipeline/cron_scheduler.py`
- **Replace or append the managed StockBatchManager block while preserving…** (1 connections) — `stock_pipeline/cron_scheduler.py`

## Relationships

- [OS Scheduler Backend Interface](OS_Scheduler_Backend_Interface.md) (16 shared connections)
- [Cron Job Schedule Persistence](Cron_Job_Schedule_Persistence.md) (15 shared connections)
- [Windows Task Scheduler Backend](Windows_Task_Scheduler_Backend.md) (12 shared connections)
- [Cron Job Runner & GFlow Prefs](Cron_Job_Runner_&_GFlow_Prefs.md) (7 shared connections)
- [Community 1](Community_1.md) (6 shared connections)
- [Community 96](Community_96.md) (4 shared connections)
- [Community 6](Community_6.md) (2 shared connections)
- [Community 4](Community_4.md) (2 shared connections)
- [Cron Scheduler GUI CRUD Tests](Cron_Scheduler_GUI_CRUD_Tests.md) (2 shared connections)
- [Community 9](Community_9.md) (1 shared connections)

## Source Files

- `stock_pipeline/cron_scheduler.py`
- `tests/test_cron_scheduler.py`

## Audit Trail

- EXTRACTED: 89 (90%)
- INFERRED: 10 (10%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*