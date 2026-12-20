# Community 19

> 64 nodes

## Key Concepts

- **Registry** (143 connections) — `stock_pipeline/registry.py`
- **.get_asset()** (40 connections) — `stock_pipeline/registry.py`
- **.run_queue()** (24 connections) — `stock_pipeline/orchestrator.py`
- **stage_ready_assets()** (21 connections) — `stock_pipeline/staging.py`
- **.close()** (17 connections) — `stock_pipeline/registry.py`
- **.set_status_for_test()** (17 connections) — `stock_pipeline/registry.py`
- **.update_asset()** (16 connections) — `stock_pipeline/registry.py`
- **CommercialBackgroundTests** (15 connections) — `tests/test_stock_pipeline.py`
- **process_one_asset()** (14 connections) — `stock_pipeline/pipeline.py`
- **.test_smoke_assets_resume_metadata_from_existing_images_without_regeneration()** (13 connections) — `tests/test_stock_pipeline.py`
- **PipelineIsolationTests** (12 connections) — `tests/test_stock_pipeline.py`
- **mark_batch_uploaded_draft()** (12 connections) — `stock_pipeline/adobe_uploader.py`
- **.setUp()** (12 connections) — `tests/test_manager_stats.py`
- **.test_run_only_processes_assets_in_current_queue()** (12 connections) — `tests/test_stock_pipeline.py`
- **.test_background_generation_resume_staging_and_draft()** (11 connections) — `tests/test_stock_pipeline.py`
- **.test_metadata_provider_failure_resumes_without_regenerating_image()** (11 connections) — `tests/test_stock_pipeline.py`
- **.test_partial_resume_reuses_image_after_metadata_failure()** (10 connections) — `tests/test_stock_pipeline.py`
- **.test_orchestrator_is_idempotent_and_writes_asset_contract()** (10 connections) — `tests/test_stock_pipeline.py`
- **.test_orchestrator_records_image_and_metadata_api_usage_per_asset()** (10 connections) — `tests/test_stock_pipeline.py`
- **.test_only_ready_assets_are_staged_reproducibly()** (10 connections) — `tests/test_stock_pipeline.py`
- **process_batch()** (9 connections) — `stock_pipeline/pipeline.py`
- **.test_classifier_partitions_all_states_and_platforms()** (9 connections) — `tests/test_manager_stats.py`
- **.background_queue()** (9 connections) — `tests/test_stock_pipeline.py`
- **.test_upload_completion_only_marks_assets_in_that_batch()** (9 connections) — `tests/test_stock_pipeline.py`
- **.test_skip_metadata_stops_at_metadata_pending()** (9 connections) — `tests/test_stock_pipeline.py`
- *... and 39 more nodes in this community*

## Relationships

- [Community 3](Community_3.md) (61 shared connections)
- [Community 16](Community_16.md) (39 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (29 shared connections)
- [Community 57](Community_57.md) (23 shared connections)
- [Community 1](Community_1.md) (21 shared connections)
- [Community 25](Community_25.md) (19 shared connections)
- [Community 14](Community_14.md) (13 shared connections)
- [Community 37](Community_37.md) (13 shared connections)
- [Community 52](Community_52.md) (10 shared connections)
- [Batch Manager Run Loop](Batch_Manager_Run_Loop.md) (8 shared connections)
- [Community 61](Community_61.md) (7 shared connections)
- [Community 89](Community_89.md) (7 shared connections)

## Source Files

- `stock_pipeline/adobe_uploader.py`
- `stock_pipeline/orchestrator.py`
- `stock_pipeline/pipeline.py`
- `stock_pipeline/registry.py`
- `stock_pipeline/staging.py`
- `tests/test_dreamstime_rejections.py`
- `tests/test_manager_stats.py`
- `tests/test_performance_import.py`
- `tests/test_stock_pipeline.py`

## Audit Trail

- EXTRACTED: 277 (63%)
- INFERRED: 166 (37%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*