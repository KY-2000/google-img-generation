# Community 69

> 23 nodes

## Key Concepts

- **new_run_dir()** (40 connections) — `stock_pipeline/batch_manager.py`
- **worker()** (37 connections) — `stock_batch_manager.py`
- **.test_queue_check_waits_for_clean_worktree_then_opens_a_fresh_preview()** (7 connections) — `tests/test_batch_manager.py`
- **.test_offline_dreamstime_pauses_with_a_sound_and_resumes_when_history_returns()** (5 connections) — `tests/test_batch_manager.py`
- **.test_offline_test_checks_only_r02_without_production_state()** (5 connections) — `tests/test_batch_manager.py`
- **.test_offline_worker_simulates_selected_parallel_layout()** (5 connections) — `tests/test_batch_manager.py`
- **.test_preview_worker_reports_idle_queue_handoff_without_starting_production()** (5 connections) — `tests/test_batch_manager.py`
- **.test_queued_worker_refuses_a_json_changed_since_it_was_added()** (5 connections) — `tests/test_batch_manager.py`
- **.test_queued_worker_runs_reviewed_selection_for_its_platform()** (5 connections) — `tests/test_batch_manager.py`
- **.test_worker_waits_for_confirmation_and_rejects_changed_queue()** (5 connections) — `tests/test_batch_manager.py`
- **log()** (4 connections) — `stock_batch_manager.py`
- **wait()** (4 connections) — `tests/test_batch_manager.py`
- **.test_queue_check_can_be_canceled_while_worktree_is_dirty()** (3 connections) — `tests/test_batch_manager.py`
- **.test_worker_recovery_mode_skips_git_sync()** (3 connections) — `tests/test_manager_stats.py`
- **reviewed_selection()** (2 connections) — `stock_batch_manager.py`
- **simulate_asset_progress()** (2 connections) — `stock_batch_manager.py`
- **emit()** (2 connections) — `stock_batch_manager.py`
- **simulation_log()** (2 connections) — `stock_batch_manager.py`
- **.test_error_log_button_copies_redacted_failure_and_opens_exact_chat()** (2 connections) — `tests/test_batch_manager.py`
- **.test_error_log_button_recopies_the_current_run_before_a_report_exists()** (2 connections) — `tests/test_batch_manager.py`
- **.test_task_queue_advances_only_after_a_completed_worker()** (2 connections) — `tests/test_batch_manager.py`
- **wait()** (1 connections) — `tests/test_batch_manager.py`
- **capture()** (1 connections) — `tests/test_batch_manager.py`

## Relationships

- [Community 14](Community_14.md) (17 shared connections)
- [Community 9](Community_9.md) (14 shared connections)
- [Community 43](Community_43.md) (12 shared connections)
- [Community 45](Community_45.md) (10 shared connections)
- [Community 16](Community_16.md) (9 shared connections)
- [Community 59](Community_59.md) (3 shared connections)
- [GFlow Safety & Failure Tracking](GFlow_Safety_&_Failure_Tracking.md) (3 shared connections)
- [Local SD-CLI Memory Budget & Retry](Local_SD-CLI_Memory_Budget_&_Retry.md) (2 shared connections)
- [Community 1](Community_1.md) (2 shared connections)
- [Community 52](Community_52.md) (2 shared connections)
- [Community 67](Community_67.md) (2 shared connections)
- [Community 17](Community_17.md) (2 shared connections)

## Source Files

- `stock_batch_manager.py`
- `stock_pipeline/batch_manager.py`
- `tests/test_batch_manager.py`
- `tests/test_manager_stats.py`

## Audit Trail

- EXTRACTED: 109 (92%)
- INFERRED: 9 (8%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*