# Cron Scheduler GUI CRUD Tests

> 9 nodes

## Key Concepts

- **FakeOSBackend** (8 connections) — `tests/test_cron_scheduler.py`
- **.sync_job()** (5 connections) — `tests/test_cron_scheduler.py`
- **.test_cron_tab_full_crud_and_desktop_mount()** (4 connections) — `tests/test_cron_scheduler.py`
- **.to_dict()** (3 connections) — `stock_pipeline/cron_scheduler.py`
- **Path** (3 connections)
- **CronSchedulerTabGuiTests** (2 connections) — `tests/test_cron_scheduler.py`
- **.list_installed_statuses()** (2 connections) — `tests/test_cron_scheduler.py`
- **.remove_job()** (2 connections) — `tests/test_cron_scheduler.py`
- **fake_runner()** (1 connections) — `tests/test_cron_scheduler.py`

## Relationships

- [Community 32](Community_32.md) (5 shared connections)
- [OS Scheduler Backend Interface](OS_Scheduler_Backend_Interface.md) (2 shared connections)
- [Windows Task Scheduler Backend](Windows_Task_Scheduler_Backend.md) (1 shared connections)
- [Desktop GUI Task & Log Controls](Desktop_GUI_Task_&_Log_Controls.md) (1 shared connections)
- [Community 110](Community_110.md) (1 shared connections)

## Source Files

- `stock_pipeline/cron_scheduler.py`
- `tests/test_cron_scheduler.py`

## Audit Trail

- EXTRACTED: 17 (85%)
- INFERRED: 3 (15%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*