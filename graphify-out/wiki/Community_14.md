# Community 14

> 95 nodes

## Key Concepts

- **ManagerTests** (102 connections) — `tests/test_batch_manager.py`
- **.production()** (71 connections) — `tests/test_batch_manager.py`
- **.write()** (69 connections) — `tests/test_batch_manager.py`
- **.run_batch()** (54 connections) — `tests/test_batch_manager.py`
- **preview_queues()** (21 connections) — `stock_pipeline/batch_manager.py`
- **.list_assets()** (20 connections) — `stock_pipeline/registry.py`
- **.test_dreamstime_both_lanes_allocate_ids_separate_from_adobe()** (11 connections) — `tests/test_batch_manager.py`
- **.test_gflow_fallback_local_serializes_gpu_and_persists_gui_and_cli_options()** (11 connections) — `tests/test_batch_manager.py`
- **.test_dreamstime_backfills_only_baseline_queues_with_verified_adobe_assets()** (10 connections) — `tests/test_batch_manager.py`
- **.test_dreamstime_resumes_csv_without_reupload_and_leaves_adobe_available()** (10 connections) — `tests/test_batch_manager.py`
- **.test_gflow_resumes_after_upscale_failure_and_cooldown()** (9 connections) — `tests/test_batch_manager.py`
- **.test_gflow_retries_a_rejected_upscale_with_the_same_media_id()** (9 connections) — `tests/test_batch_manager.py`
- **.test_legacy_finder_reuses_original_run_and_example_does_not_claim_ids()** (8 connections) — `tests/test_batch_manager.py`
- **.test_gflow_fallback_local_switches_directly_to_q8_encoder_q4_4k_without_vertex()** (7 connections) — `tests/test_batch_manager.py`
- **.test_gflow_stop_during_activity_pause_defers_the_asset_without_vertex()** (7 connections) — `tests/test_batch_manager.py`
- **.test_image_429_stops_queued_assets_and_resume_reuses_active_success()** (7 connections) — `tests/test_batch_manager.py`
- **.test_nano3_gflow_only_batch_uses_native_2k_and_reports_failure_without_fallback()** (7 connections) — `tests/test_batch_manager.py`
- **.test_nim_chain_stops_at_first_valid_model()** (7 connections) — `tests/test_batch_manager.py`
- **.test_resumed_adobe_batch_regenerates_short_metadata_on_existing_image()** (7 connections) — `tests/test_batch_manager.py`
- **.test_database_failure_after_browser_receipt_is_recovered_without_reupload()** (6 connections) — `tests/test_batch_manager.py`
- **.test_dreamstime_resume_replaces_legacy_adobe_metadata_without_regenerating_image()** (6 connections) — `tests/test_batch_manager.py`
- **.test_exit_success_without_receipt_does_not_mark_uploaded()** (6 connections) — `tests/test_batch_manager.py`
- **.test_gflow_retries_without_thinking_level_only_when_flow_has_no_control()** (6 connections) — `tests/test_batch_manager.py`
- **.test_hydrogen_metadata_uses_the_vertex_client()** (6 connections) — `tests/test_batch_manager.py`
- **.test_metadata_model_selection_reaches_vertex_and_records_actual_model()** (6 connections) — `tests/test_batch_manager.py`
- *... and 70 more nodes in this community*

## Relationships

- [Community 45](Community_45.md) (55 shared connections)
- [Community 10](Community_10.md) (24 shared connections)
- [Community 16](Community_16.md) (16 shared connections)
- [Community 9](Community_9.md) (13 shared connections)
- [Community 57](Community_57.md) (8 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (6 shared connections)
- [Community 3](Community_3.md) (5 shared connections)
- [Metadata Fallback & Dreamstime Recovery](Metadata_Fallback_&_Dreamstime_Recovery.md) (4 shared connections)
- [Community 19](Community_19.md) (4 shared connections)
- [Community 17](Community_17.md) (3 shared connections)
- [Desktop Manager Queue Handoff](Desktop_Manager_Queue_Handoff.md) (2 shared connections)
- [GFlow Multi-Profile Image Routing](GFlow_Multi-Profile_Image_Routing.md) (2 shared connections)

## Source Files

- `stock_pipeline/batch_manager.py`
- `stock_pipeline/registry.py`
- `tests/test_batch_manager.py`

## Audit Trail

- EXTRACTED: 372 (88%)
- INFERRED: 50 (12%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*