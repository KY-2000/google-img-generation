# Community 96

> 7 nodes

## Key Concepts

- **.validate()** (17 connections) — `stock_pipeline/cron_scheduler.py`
- **parse_times()** (9 connections) — `stock_pipeline/cron_scheduler.py`
- **.build_job_from_form()** (6 connections) — `stock_pipeline/manager_cron_tab.py`
- **new_job_id()** (6 connections) — `stock_pipeline/cron_scheduler.py`
- **normalize_weekdays()** (2 connections) — `stock_pipeline/cron_scheduler.py`
- **.test_parse_times_supports_multiple_daily_slots_and_chinese_delimiters()** (2 connections) — `tests/test_cron_scheduler.py`
- **Parse one or more HH:MM daily execution times into a sorted, unique list.** (1 connections) — `stock_pipeline/cron_scheduler.py`

## Relationships

- [Windows Task Scheduler Backend](Windows_Task_Scheduler_Backend.md) (6 shared connections)
- [Cron Job Schedule Persistence](Cron_Job_Schedule_Persistence.md) (6 shared connections)
- [Linux Crontab Scheduler Backend](Linux_Crontab_Scheduler_Backend.md) (4 shared connections)
- [Desktop Cron Scheduler Tab UI](Desktop_Cron_Scheduler_Tab_UI.md) (4 shared connections)
- [OS Scheduler Backend Interface](OS_Scheduler_Backend_Interface.md) (3 shared connections)
- [Cron Job Runner & GFlow Prefs](Cron_Job_Runner_&_GFlow_Prefs.md) (2 shared connections)
- [Community 9](Community_9.md) (1 shared connections)
- [Community 1](Community_1.md) (1 shared connections)

## Source Files

- `stock_pipeline/cron_scheduler.py`
- `stock_pipeline/manager_cron_tab.py`
- `tests/test_cron_scheduler.py`

## Audit Trail

- EXTRACTED: 23 (66%)
- INFERRED: 12 (34%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*