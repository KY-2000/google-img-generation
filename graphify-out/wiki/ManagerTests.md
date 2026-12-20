# ManagerTests

> God node · 102 connections · `tests/test_batch_manager.py`

**Community:** [Community 43](Community_43.md)

## Connections by Relation

### contains
- test_batch_manager.py `EXTRACTED`

### method
- .production() `EXTRACTED`
- .write() `EXTRACTED`
- .run_batch() `EXTRACTED`
- .test_both_lanes_upload_independently_and_resume_with_distinct_ids() `EXTRACTED`
- .test_add_from_idle_preview_starts_first_task_after_worker_exits() `EXTRACTED`
- .test_dreamstime_both_lanes_allocate_ids_separate_from_adobe() `EXTRACTED`
- .test_gflow_fallback_local_serializes_gpu_and_persists_gui_and_cli_options() `EXTRACTED`
- .test_queue_preview_selects_only_ready_jsons_for_each_route() `EXTRACTED`
- .test_dreamstime_backfills_only_baseline_queues_with_verified_adobe_assets() `EXTRACTED`
- .test_dreamstime_resumes_csv_without_reupload_and_leaves_adobe_available() `EXTRACTED`
- .test_nemotron_429_switches_to_vertex_without_retrying_nim() `EXTRACTED`
- .test_both_preview_confirms_exact_queues_per_lane() `EXTRACTED`
- .test_hydrogen_503_switches_remaining_metadata_to_vertex_flash() `EXTRACTED`
- .test_gflow_resumes_after_upscale_failure_and_cooldown() `EXTRACTED`
- .test_gflow_retries_a_rejected_upscale_with_the_same_media_id() `EXTRACTED`
- .metadata() `EXTRACTED`
- .test_local_preparation_uses_current_checkout_while_cloud_holds_lock() `EXTRACTED`
- .test_queued_worker_reports_when_a_task_reaches_its_image_limit() `EXTRACTED`
- .test_legacy_finder_reuses_original_run_and_example_does_not_claim_ids() `EXTRACTED`
- .test_image_429_stops_queued_assets_and_resume_reuses_active_success() `EXTRACTED`
- *…and 76 more `method` connection(s) not listed (lowest-degree first to go)*

### references
- 3. 核心枢纽节点（God Nodes） `INFERRED`

### uses
- [StockPipeline](StockPipeline.md) `INFERRED`
- [GFlowImages](GFlowImages.md) `INFERRED`
- GFlowPacing `INFERRED`
- GFlowDeferred `INFERRED`

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*