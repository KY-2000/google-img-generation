# Community 90

> 6 nodes

## Key Concepts

- **open_desktop_target()** (12 connections) — `stock_pipeline/manager_runtime.py`
- **.open_path()** (5 connections) — `stock_batch_manager.py`
- **.open_commit()** (4 connections) — `stock_batch_manager.py`
- **.open_error_in_chatgpt()** (4 connections) — `stock_batch_manager.py`
- **.open_output_folder()** (2 connections) — `stock_batch_manager.py`
- **.open_logs_folder()** (2 connections) — `stock_pipeline/manager_cron_tab.py`

## Relationships

- [Desktop Manager Queue Handoff](Desktop_Manager_Queue_Handoff.md) (5 shared connections)
- [Desktop GUI Task & Log Controls](Desktop_GUI_Task_&_Log_Controls.md) (4 shared connections)
- [Community 9](Community_9.md) (3 shared connections)
- [Desktop Cron Scheduler Tab UI](Desktop_Cron_Scheduler_Tab_UI.md) (2 shared connections)
- [Community 24](Community_24.md) (1 shared connections)
- [Community 6](Community_6.md) (1 shared connections)
- [Video Queue & GFlow Auth](Video_Queue_&_GFlow_Auth.md) (1 shared connections)
- [Cron Job Schedule Persistence](Cron_Job_Schedule_Persistence.md) (1 shared connections)
- [Community 4](Community_4.md) (1 shared connections)

## Source Files

- `stock_batch_manager.py`
- `stock_pipeline/manager_cron_tab.py`
- `stock_pipeline/manager_runtime.py`

## Audit Trail

- EXTRACTED: 24 (100%)
- INFERRED: 0 (0%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*