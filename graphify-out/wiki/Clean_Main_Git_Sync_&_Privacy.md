# Clean Main Git Sync & Privacy

> 21 nodes

## Key Concepts

- **git_sync()** (20 connections) — `stock_pipeline/manager_runtime.py`
- **GitAndPrivacyTests** (14 connections) — `tests/test_batch_manager.py`
- **push_to_main()** (13 connections) — `stock_pipeline/manager_runtime.py`
- **.push_code()** (8 connections) — `stock_batch_manager.py`
- **_manager_git()** (5 connections) — `stock_pipeline/manager_runtime.py`
- **.set_busy()** (5 connections) — `stock_pipeline/manager_stats_tab.py`
- **push()** (4 connections) — `stock_batch_manager.py`
- **.divergent_sync()** (3 connections) — `tests/test_batch_manager.py`
- **.test_diverged_sync_merges_new_incoming_json_without_rewriting_local_history()** (3 connections) — `tests/test_batch_manager.py`
- **.test_diverged_sync_refuses_remote_code_and_overwriting_local_queue_files()** (3 connections) — `tests/test_batch_manager.py`
- **git()** (2 connections) — `stock_pipeline/manager_runtime.py`
- **_name_status()** (2 connections) — `stock_pipeline/manager_runtime.py`
- **.test_clean_local_main_may_already_contain_fetched_main()** (2 connections) — `tests/test_batch_manager.py`
- **.test_dirty_worktree_never_fetches_or_resets()** (2 connections) — `tests/test_batch_manager.py`
- **.test_log_redaction()** (2 connections) — `tests/test_batch_manager.py`
- **.test_network_error_stops_before_merge_and_does_not_log_credentials()** (2 connections) — `tests/test_batch_manager.py`
- **.test_push_only_sends_committed_main_to_remote_main()** (2 connections) — `tests/test_batch_manager.py`
- **.test_push_rejects_unexpected_push_url_before_sending()** (2 connections) — `tests/test_batch_manager.py`
- **.test_push_reports_non_fast_forward_without_retrying()** (2 connections) — `tests/test_batch_manager.py`
- **.test_sync_counts_only_new_or_updated_jsons_at_the_applied_commit()** (2 connections) — `tests/test_batch_manager.py`
- **.test_preview_platform_progress_formatting_is_human_readable()** (1 connections) — `tests/test_batch_manager.py`

## Relationships

- [Community 9](Community_9.md) (20 shared connections)
- [Desktop Manager Queue Handoff](Desktop_Manager_Queue_Handoff.md) (3 shared connections)
- [Desktop GUI Task & Log Controls](Desktop_GUI_Task_&_Log_Controls.md) (2 shared connections)
- [Statistics & Recovery Tab UI](Statistics_&_Recovery_Tab_UI.md) (2 shared connections)
- [Queue Preview Filter Controls](Queue_Preview_Filter_Controls.md) (1 shared connections)
- [Community 45](Community_45.md) (1 shared connections)
- [Community 4](Community_4.md) (1 shared connections)
- [Community 1](Community_1.md) (1 shared connections)

## Source Files

- `stock_batch_manager.py`
- `stock_pipeline/manager_runtime.py`
- `stock_pipeline/manager_stats_tab.py`
- `tests/test_batch_manager.py`

## Audit Trail

- EXTRACTED: 61 (94%)
- INFERRED: 4 (6%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*