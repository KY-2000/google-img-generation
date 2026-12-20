# StockPipeline

> God node · 83 connections · `stock_pipeline/orchestrator.py`

**Community:** [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md)

## Connections by Relation

### calls
- main() `EXTRACTED`
- .test_recovery_modes_images_metadata_uploads_step_by_step() `EXTRACTED`
- .test_cli_recovery_and_gui_anti_waf_controls_and_probe_backoff_pills() `EXTRACTED`
- .test_recovery_mode_all_end_to_end() `EXTRACTED`
- .test_retry_uploads_excludes_metadata_that_still_fails_after_regeneration() `EXTRACTED`
- .test_recovery_parallel_workers_and_dreamstime_upload_event() `EXTRACTED`
- .test_retry_uploads_regenerates_short_keyword_lists_before_staging() `EXTRACTED`
- .test_orchestrator_only_runs_minimax_when_all_4_profiles_fail() `EXTRACTED`
- .test_max_images_defers_remaining_failed_images_without_losing_them() `EXTRACTED`
- .test_smoke_assets_resume_metadata_from_existing_images_without_regeneration() `EXTRACTED`
- .test_no_double_counting_between_event_tables_and_reports() `EXTRACTED`
- .test_run_only_processes_assets_in_current_queue() `EXTRACTED`
- .test_background_generation_resume_staging_and_draft() `EXTRACTED`
- .test_run_recovery_wires_gflow_profiles_into_gflow_client() `EXTRACTED`
- .test_metadata_provider_failure_resumes_without_regenerating_image() `EXTRACTED`
- .test_partial_resume_reuses_image_after_metadata_failure() `EXTRACTED`
- .test_nemotron_429_switches_to_vertex_without_retrying_nim() `EXTRACTED`
- .test_orchestrator_is_idempotent_and_writes_asset_contract() `EXTRACTED`
- .test_orchestrator_records_image_and_metadata_api_usage_per_asset() `EXTRACTED`
- .test_skip_metadata_stops_at_metadata_pending() `EXTRACTED`
- *…and 19 more `calls` connection(s) not listed (lowest-degree first to go)*

### contains
- orchestrator.py `EXTRACTED`

### imports
- batch_manager.py `EXTRACTED`
- manager_stats.py `EXTRACTED`
- test_stock_pipeline.py `EXTRACTED`
- test_batch_manager.py `EXTRACTED`
- run_stock_pipeline.py `EXTRACTED`
- test_gflow_profiles.py `EXTRACTED`
- manager_lanes.py `EXTRACTED`
- test_manager_stats.py `EXTRACTED`
- managed_rejections.py `EXTRACTED`
- test_cli_metadata.py `EXTRACTED`

### inherits
- LocalStockPipeline `EXTRACTED`
- _RejectionMetadata `EXTRACTED`

### method
- .process_asset() `EXTRACTED`
- .run_queue() `EXTRACTED`
- ._with_retries() `EXTRACTED`
- .__init__() `EXTRACTED`
- ._emit_progress() `EXTRACTED`
- ._asset_dir() `EXTRACTED`
- ._get_metadata_client() `EXTRACTED`
- ._manifest() `EXTRACTED`
- ._get_image_client() `EXTRACTED`
- ._record_model_call() `EXTRACTED`
- ._record_asset_event() `EXTRACTED`
- ._get_google_client() `EXTRACTED`
- ._record_usage() `EXTRACTED`
- ._show_countdown() `EXTRACTED`
- ._resource() `EXTRACTED`
- .refresh_manifests() `EXTRACTED`

### references
- 3. 核心枢纽节点（God Nodes） `INFERRED`

### uses
- [ManagerTests](ManagerTests.md) `INFERRED`
- [run_recovery()](run_recovery.md) `INFERRED`
- [run_manager()](run_manager.md) `INFERRED`
- [GFlowImages](GFlowImages.md) `INFERRED`
- StatisticsAndRecoveryTests `INFERRED`
- CommercialBackgroundTests `INFERRED`
- GFlowDeferred `INFERRED`
- PipelineIsolationTests `INFERRED`
- GFlowAntiWafTests `INFERRED`
- MetadataChainFallbackPipelineTests `INFERRED`
- FlowSubmitUncertain `INFERRED`
- LocalGenerationStopped `INFERRED`
- CliLanesAndRecoveryWiringTests `INFERRED`
- OrchestratorMultiProfileFallbackTests `INFERRED`

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*