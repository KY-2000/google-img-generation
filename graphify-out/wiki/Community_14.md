# Community 14

> 48 nodes

## Key Concepts

- **.production()** (71 connections) — `tests/test_batch_manager.py`
- **.write()** (69 connections) — `tests/test_batch_manager.py`
- **.run_batch()** (54 connections) — `tests/test_batch_manager.py`
- **.list_assets()** (20 connections) — `stock_pipeline/registry.py`
- **.test_nemotron_429_switches_to_vertex_without_retrying_nim()** (10 connections) — `tests/test_batch_manager.py`
- **.test_hydrogen_503_switches_remaining_metadata_to_vertex_flash()** (9 connections) — `tests/test_batch_manager.py`
- **.test_gflow_fallback_local_switches_directly_to_q8_encoder_q4_4k_without_vertex()** (7 connections) — `tests/test_batch_manager.py`
- **.test_gflow_stop_during_activity_pause_defers_the_asset_without_vertex()** (7 connections) — `tests/test_batch_manager.py`
- **.test_nim_chain_stops_at_first_valid_model()** (7 connections) — `tests/test_batch_manager.py`
- **.test_resumed_adobe_batch_regenerates_short_metadata_on_existing_image()** (7 connections) — `tests/test_batch_manager.py`
- **.test_database_failure_after_browser_receipt_is_recovered_without_reupload()** (6 connections) — `tests/test_batch_manager.py`
- **.test_exit_success_without_receipt_does_not_mark_uploaded()** (6 connections) — `tests/test_batch_manager.py`
- **.test_hydrogen_metadata_uses_the_vertex_client()** (6 connections) — `tests/test_batch_manager.py`
- **.test_metadata_model_selection_reaches_vertex_and_records_actual_model()** (6 connections) — `tests/test_batch_manager.py`
- **.test_parallel_metadata_retry_sends_and_clears_countdown()** (6 connections) — `tests/test_batch_manager.py`
- **.test_adobe_batch_retries_a_windows_access_denied_during_staging()** (5 connections) — `tests/test_batch_manager.py`
- **.test_baseline_skips_old_files_but_not_new_or_changed_inputs()** (5 connections) — `tests/test_batch_manager.py`
- **.test_interruption_after_atomic_image_write_reuses_image()** (5 connections) — `tests/test_batch_manager.py`
- **.test_metadata_qc_repairs_once_then_resumes_with_rejection_reason()** (5 connections) — `tests/test_batch_manager.py`
- **.test_parallel_generation_overlaps_calls_and_honors_image_limit()** (5 connections) — `tests/test_batch_manager.py`
- **.test_parallel_stop_finishes_active_assets_without_starting_another()** (5 connections) — `tests/test_batch_manager.py`
- **.test_production_finder_order_combined_batch_and_idempotency()** (5 connections) — `tests/test_batch_manager.py`
- **.test_cooperative_stop_completes_current_asset_then_resumes()** (4 connections) — `tests/test_batch_manager.py`
- **.test_dreamstime_nim_chain_keeps_mistral_and_falls_back_directly_to_flash()** (4 connections) — `tests/test_batch_manager.py`
- **.test_dreamstime_preparation_does_not_contact_upload_service()** (4 connections) — `tests/test_batch_manager.py`
- *... and 23 more nodes in this community*

## Relationships

- [Community 43](Community_43.md) (41 shared connections)
- [Community 67](Community_67.md) (22 shared connections)
- [Community 69](Community_69.md) (17 shared connections)
- [Community 104](Community_104.md) (14 shared connections)
- [Community 19](Community_19.md) (13 shared connections)
- [Community 45](Community_45.md) (12 shared connections)
- [Metadata Fallback & Dreamstime Recovery](Metadata_Fallback_&_Dreamstime_Recovery.md) (11 shared connections)
- [Community 16](Community_16.md) (8 shared connections)
- [Community 3](Community_3.md) (4 shared connections)
- [Community 59](Community_59.md) (4 shared connections)
- [Community 57](Community_57.md) (3 shared connections)
- [Community 95](Community_95.md) (3 shared connections)

## Source Files

- `stock_pipeline/registry.py`
- `tests/test_batch_manager.py`

## Audit Trail

- EXTRACTED: 255 (90%)
- INFERRED: 29 (10%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*