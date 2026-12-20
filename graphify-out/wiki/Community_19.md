# Community 19

> 64 nodes

## Key Concepts

- **sample_queue()** (42 connections) — `tests/test_stock_pipeline.py`
- **.get_asset()** (40 connections) — `stock_pipeline/registry.py`
- **sample_asset()** (34 connections) — `tests/test_stock_pipeline.py`
- **.register_queue()** (32 connections) — `stock_pipeline/registry.py`
- **.run_queue()** (24 connections) — `stock_pipeline/orchestrator.py`
- **.close()** (17 connections) — `stock_pipeline/registry.py`
- **CommercialBackgroundTests** (15 connections) — `tests/test_stock_pipeline.py`
- **.test_orchestrator_only_runs_minimax_when_all_4_profiles_fail()** (13 connections) — `tests/test_gflow_profiles.py`
- **.test_smoke_assets_resume_metadata_from_existing_images_without_regeneration()** (13 connections) — `tests/test_stock_pipeline.py`
- **PipelineIsolationTests** (12 connections) — `tests/test_stock_pipeline.py`
- **mark_batch_uploaded_draft()** (12 connections) — `stock_pipeline/adobe_uploader.py`
- **.test_run_only_processes_assets_in_current_queue()** (12 connections) — `tests/test_stock_pipeline.py`
- **RegistryTests** (11 connections) — `tests/test_stock_pipeline.py`
- **.test_background_generation_resume_staging_and_draft()** (11 connections) — `tests/test_stock_pipeline.py`
- **.test_metadata_provider_failure_resumes_without_regenerating_image()** (11 connections) — `tests/test_stock_pipeline.py`
- **.test_partial_resume_reuses_image_after_metadata_failure()** (10 connections) — `tests/test_stock_pipeline.py`
- **.test_orchestrator_is_idempotent_and_writes_asset_contract()** (10 connections) — `tests/test_stock_pipeline.py`
- **.test_orchestrator_records_image_and_metadata_api_usage_per_asset()** (10 connections) — `tests/test_stock_pipeline.py`
- **.background_queue()** (9 connections) — `tests/test_stock_pipeline.py`
- **.test_upload_completion_only_marks_assets_in_that_batch()** (9 connections) — `tests/test_stock_pipeline.py`
- **.test_skip_metadata_stops_at_metadata_pending()** (9 connections) — `tests/test_stock_pipeline.py`
- **.test_failed_asset_does_not_stop_batch_and_resume_skips_completed()** (8 connections) — `tests/test_stock_pipeline.py`
- **.test_retryable_generation_error_is_retried()** (8 connections) — `tests/test_stock_pipeline.py`
- **.transition()** (7 connections) — `stock_pipeline/registry.py`
- **.test_import_updates_known_assets_and_rejects_unknown_assets()** (7 connections) — `tests/test_performance_import.py`
- *... and 39 more nodes in this community*

## Relationships

- [Community 16](Community_16.md) (63 shared connections)
- [Community 1](Community_1.md) (27 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (24 shared connections)
- [Community 57](Community_57.md) (19 shared connections)
- [Community 10](Community_10.md) (17 shared connections)
- [Community 3](Community_3.md) (11 shared connections)
- [Community 9](Community_9.md) (7 shared connections)
- [Community 70](Community_70.md) (5 shared connections)
- [Community 6](Community_6.md) (4 shared connections)
- [Community 14](Community_14.md) (4 shared connections)
- [Community 56](Community_56.md) (3 shared connections)
- [GFlow Safety & Failure Tracking](GFlow_Safety_&_Failure_Tracking.md) (3 shared connections)

## Source Files

- `stock_pipeline/adobe_uploader.py`
- `stock_pipeline/orchestrator.py`
- `stock_pipeline/registry.py`
- `tests/test_candidate_import.py`
- `tests/test_cli_metadata.py`
- `tests/test_gflow_profiles.py`
- `tests/test_performance_import.py`
- `tests/test_stock_pipeline.py`

## Audit Trail

- EXTRACTED: 223 (63%)
- INFERRED: 130 (37%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*