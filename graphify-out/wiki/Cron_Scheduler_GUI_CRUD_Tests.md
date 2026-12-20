# Cron Scheduler GUI CRUD Tests

> 7 nodes

## Key Concepts

- **FakeOSBackend** (8 connections) — `tests/test_cron_scheduler.py`
- **.test_cron_tab_full_crud_and_desktop_mount()** (4 connections) — `tests/test_cron_scheduler.py`
- **Path** (3 connections)
- **CronSchedulerTabGuiTests** (2 connections) — `tests/test_cron_scheduler.py`
- **.list_installed_statuses()** (2 connections) — `tests/test_cron_scheduler.py`
- **.remove_job()** (2 connections) — `tests/test_cron_scheduler.py`
- **fake_runner()** (1 connections) — `tests/test_cron_scheduler.py`

## Relationships

- [Cron Job Schedule Persistence](Cron_Job_Schedule_Persistence.md) (3 shared connections)
- [Linux Crontab Scheduler Backend](Linux_Crontab_Scheduler_Backend.md) (2 shared connections)
- [Windows Task Scheduler Backend](Windows_Task_Scheduler_Backend.md) (1 shared connections)
- [OS Scheduler Backend Interface](OS_Scheduler_Backend_Interface.md) (1 shared connections)
- [Desktop GUI Task & Log Controls](Desktop_GUI_Task_&_Log_Controls.md) (1 shared connections)

## Source Files

- `tests/test_cron_scheduler.py`

## Audit Trail

- EXTRACTED: 13 (87%)
- INFERRED: 2 (13%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*