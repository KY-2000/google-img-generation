# Community 16

> 59 nodes

## Key Concepts

- **Registry** (143 connections) — `stock_pipeline/registry.py`
- **.test_recovery_modes_images_metadata_uploads_step_by_step()** (23 connections) — `tests/test_manager_stats.py`
- **StatisticsAndRecoveryTests** (19 connections) — `tests/test_manager_stats.py`
- **.test_recovery_mode_all_end_to_end()** (18 connections) — `tests/test_manager_stats.py`
- **.set_status_for_test()** (17 connections) — `stock_pipeline/registry.py`
- **.update_asset()** (16 connections) — `stock_pipeline/registry.py`
- **.test_retry_uploads_excludes_metadata_that_still_fails_after_regeneration()** (16 connections) — `tests/test_manager_stats.py`
- **process_one_asset()** (14 connections) — `stock_pipeline/pipeline.py`
- **.test_recovery_parallel_workers_and_dreamstime_upload_event()** (14 connections) — `tests/test_manager_stats.py`
- **.test_retry_uploads_regenerates_short_keyword_lists_before_staging()** (14 connections) — `tests/test_manager_stats.py`
- **._write_good_asset_files()** (14 connections) — `tests/test_manager_stats.py`
- **.test_max_images_defers_remaining_failed_images_without_losing_them()** (13 connections) — `tests/test_manager_stats.py`
- **.setUp()** (12 connections) — `tests/test_manager_stats.py`
- **_png_bytes()** (12 connections) — `tests/test_manager_stats.py`
- **._seed_queue()** (12 connections) — `tests/test_manager_stats.py`
- **.test_no_double_counting_between_event_tables_and_reports()** (12 connections) — `tests/test_manager_stats.py`
- **.test_only_ready_assets_are_staged_reproducibly()** (10 connections) — `tests/test_stock_pipeline.py`
- **process_batch()** (9 connections) — `stock_pipeline/pipeline.py`
- **.test_classifier_partitions_all_states_and_platforms()** (9 connections) — `tests/test_manager_stats.py`
- **.test_manual_transfer_keeps_adobe_record_and_uploads_only_unseen_ast_images()** (8 connections) — `tests/test_dreamstime_rejections.py`
- **fake_pipeline()** (8 connections) — `tests/test_manager_stats.py`
- **_write_receipts()** (8 connections) — `tests/test_manager_stats.py`
- **.mark_failed()** (7 connections) — `stock_pipeline/registry.py`
- **process()** (6 connections) — `stock_pipeline/batch_manager.py`
- **process_worker()** (6 connections) — `stock_pipeline/manager_stats.py`
- *... and 34 more nodes in this community*

## Relationships

- [Community 19](Community_19.md) (63 shared connections)
- [Community 1](Community_1.md) (33 shared connections)
- [Community 9](Community_9.md) (30 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (20 shared connections)
- [Community 14](Community_14.md) (16 shared connections)
- [Community 10](Community_10.md) (16 shared connections)
- [Community 57](Community_57.md) (14 shared connections)
- [Community 3](Community_3.md) (12 shared connections)
- [Community 45](Community_45.md) (11 shared connections)
- [Statistics & Recovery Tab UI](Statistics_&_Recovery_Tab_UI.md) (8 shared connections)
- [Batch Manager Run Loop](Batch_Manager_Run_Loop.md) (5 shared connections)
- [Queue State & Asset Inspection](Queue_State_&_Asset_Inspection.md) (4 shared connections)

## Source Files

- `stock_pipeline/batch_manager.py`
- `stock_pipeline/manager_stats.py`
- `stock_pipeline/pipeline.py`
- `stock_pipeline/registry.py`
- `tests/test_dreamstime_rejections.py`
- `tests/test_manager_stats.py`
- `tests/test_stock_pipeline.py`

## Audit Trail

- EXTRACTED: 287 (73%)
- INFERRED: 106 (27%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*