# Community 45

> 49 nodes

## Key Concepts

- **new_run_dir()** (40 connections) — `stock_pipeline/batch_manager.py`
- **worker()** (37 connections) — `stock_batch_manager.py`
- **run_lanes()** (27 connections) — `stock_pipeline/manager_lanes.py`
- **.test_add_from_idle_preview_starts_first_task_after_worker_exits()** (12 connections) — `tests/test_batch_manager.py`
- **.test_both_lanes_upload_independently_and_resume_with_distinct_ids()** (12 connections) — `tests/test_batch_manager.py`
- **preview_for_route()** (11 connections) — `stock_pipeline/manager_lanes.py`
- **.test_queue_preview_selects_only_ready_jsons_for_each_route()** (10 connections) — `tests/test_batch_manager.py`
- **preview_for_platforms()** (9 connections) — `stock_pipeline/manager_lanes.py`
- **run()** (9 connections) — `tests/test_batch_manager.py`
- **.test_both_preview_confirms_exact_queues_per_lane()** (9 connections) — `tests/test_batch_manager.py`
- **RunSettings** (8 connections) — `stock_batch_manager.py`
- **.test_local_preparation_uses_current_checkout_while_cloud_holds_lock()** (8 connections) — `tests/test_batch_manager.py`
- **.test_queued_worker_reports_when_a_task_reaches_its_image_limit()** (8 connections) — `tests/test_batch_manager.py`
- **manager()** (7 connections) — `tests/test_batch_manager.py`
- **.test_queue_check_waits_for_clean_worktree_then_opens_a_fresh_preview()** (7 connections) — `tests/test_batch_manager.py`
- **local_sources()** (6 connections) — `stock_pipeline/manager_lanes.py`
- **.test_append_preview_reads_while_production_holds_the_manager_lock()** (6 connections) — `tests/test_batch_manager.py`
- **.test_adding_after_worker_exits_with_preview_open_respects_its_outcome()** (5 connections) — `tests/test_batch_manager.py`
- **QueuedTask** (4 connections) — `stock_batch_manager.py`
- **TaskDraft** (4 connections) — `stock_batch_manager.py`
- **log()** (4 connections) — `stock_batch_manager.py`
- **run()** (4 connections) — `stock_pipeline/manager_lanes.py`
- **.test_appending_during_a_manual_run_keeps_worker_and_starts_next_after_success()** (4 connections) — `tests/test_batch_manager.py`
- **wait()** (4 connections) — `tests/test_batch_manager.py`
- **send()** (3 connections) — `stock_pipeline/manager_lanes.py`
- *... and 24 more nodes in this community*

## Relationships

- [Community 14](Community_14.md) (55 shared connections)
- [Community 9](Community_9.md) (35 shared connections)
- [Community 16](Community_16.md) (11 shared connections)
- [Desktop Manager Queue Handoff](Desktop_Manager_Queue_Handoff.md) (7 shared connections)
- [Community 57](Community_57.md) (6 shared connections)
- [Community 10](Community_10.md) (4 shared connections)
- [Community 1](Community_1.md) (3 shared connections)
- [GFlow Safety & Failure Tracking](GFlow_Safety_&_Failure_Tracking.md) (3 shared connections)
- [Community 4](Community_4.md) (3 shared connections)
- [Desktop GUI Task & Log Controls](Desktop_GUI_Task_&_Log_Controls.md) (3 shared connections)
- [Local SD-CLI Memory Budget & Retry](Local_SD-CLI_Memory_Budget_&_Retry.md) (2 shared connections)
- [Video Queue & GFlow Auth](Video_Queue_&_GFlow_Auth.md) (2 shared connections)

## Source Files

- `stock_batch_manager.py`
- `stock_pipeline/batch_manager.py`
- `stock_pipeline/manager_lanes.py`
- `tests/test_batch_manager.py`
- `tests/test_manager_stats.py`

## Audit Trail

- EXTRACTED: 203 (89%)
- INFERRED: 25 (11%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*