# Registry

> God node · 143 connections · `stock_pipeline/registry.py`

**Community:** [Community 19](Community_19.md)

## Connections by Relation

### calls
- [run_recovery()](run_recovery.md) `EXTRACTED`
- [run_manager()](run_manager.md) `EXTRACTED`
- main() `EXTRACTED`
- run_lanes() `EXTRACTED`
- collect_statistics() `EXTRACTED`
- .test_recovery_modes_images_metadata_uploads_step_by_step() `EXTRACTED`
- .test_cli_recovery_and_gui_anti_waf_controls_and_probe_backoff_pills() `EXTRACTED`
- convert_candidates() `EXTRACTED`
- preview_queues() `EXTRACTED`
- prepare_queue_asset_ids() `EXTRACTED`
- .test_recovery_mode_all_end_to_end() `EXTRACTED`
- run_adobe_rejections() `EXTRACTED`
- .test_retry_uploads_excludes_metadata_that_still_fails_after_regeneration() `EXTRACTED`
- classify_recovery_assets() `EXTRACTED`
- .test_recovery_parallel_workers_and_dreamstime_upload_event() `EXTRACTED`
- .test_retry_uploads_regenerates_short_keyword_lists_before_staging() `EXTRACTED`
- .test_orchestrator_only_runs_minimax_when_all_4_profiles_fail() `EXTRACTED`
- .test_max_images_defers_remaining_failed_images_without_losing_them() `EXTRACTED`
- .test_smoke_assets_resume_metadata_from_existing_images_without_regeneration() `EXTRACTED`
- .setUp() `EXTRACTED`
- *…and 47 more `calls` connection(s) not listed (lowest-degree first to go)*

### contains
- registry.py `EXTRACTED`

### imports
- batch_manager.py `EXTRACTED`
- manager_stats.py `EXTRACTED`
- test_stock_pipeline.py `EXTRACTED`
- test_batch_manager.py `EXTRACTED`
- orchestrator.py `EXTRACTED`
- run_stock_pipeline.py `EXTRACTED`
- test_gflow_profiles.py `EXTRACTED`
- manager_lanes.py `EXTRACTED`
- manager_queues.py `EXTRACTED`
- test_manager_stats.py `EXTRACTED`
- test_queue_planner.py `EXTRACTED`
- managed_rejections.py `EXTRACTED`
- test_dreamstime_rejections.py `EXTRACTED`
- test_cli_metadata.py `EXTRACTED`
- managed_adobe.py `EXTRACTED`
- queue_ids.py `EXTRACTED`
- candidate_conversion.py `EXTRACTED`
- adobe_uploader.py `EXTRACTED`
- staging.py `EXTRACTED`
- test_candidate_import.py `EXTRACTED`
- *…and 5 more `imports` connection(s) not listed (lowest-degree first to go)*

### method
- .get_asset() `EXTRACTED`
- .register_queue() `EXTRACTED`
- .list_assets() `EXTRACTED`
- .close() `EXTRACTED`
- .set_status_for_test() `EXTRACTED`
- .update_asset() `EXTRACTED`
- .import_candidate() `EXTRACTED`
- .transition() `EXTRACTED`
- .mark_failed() `EXTRACTED`
- .allocate_asset_id() `EXTRACTED`
- .record_asset_event() `EXTRACTED`
- .get_candidate() `EXTRACTED`
- .allocate_candidate_asset_id() `EXTRACTED`
- .record_model_call() `EXTRACTED`
- .update_performance() `EXTRACTED`
- .reset_for_metadata() `EXTRACTED`
- ._allocate_asset_id_locked() `EXTRACTED`
- .__init__() `EXTRACTED`
- .__exit__() `EXTRACTED`
- .reset_for_image() `EXTRACTED`
- *…and 2 more `method` connection(s) not listed (lowest-degree first to go)*

### references
- ._write_good_asset_files() `EXTRACTED`
- 3. 核心枢纽节点（God Nodes） `INFERRED`
- _sync_touched_queue_states() `EXTRACTED`
- .__init__() `EXTRACTED`
- .__init__() `EXTRACTED`

### uses
- runtime_queue() `INFERRED`
- stage_ready_assets() `INFERRED`
- StatisticsAndRecoveryTests `INFERRED`
- build_combined_batch() `INFERRED`
- QueueIdAllocationTests `INFERRED`
- CommercialBackgroundTests `INFERRED`
- process_one_asset() `INFERRED`
- reconcile_receipts() `INFERRED`
- DreamstimeRejectionTests `INFERRED`
- mark_batch_uploaded_draft() `INFERRED`
- PipelineIsolationTests `INFERRED`
- adopt_existing_finder_run() `INFERRED`
- dreamstime_sources() `INFERRED`
- RegistryTests `INFERRED`
- import_performance_csv() `INFERRED`
- next_available_asset_number() `INFERRED`
- process_batch() `INFERRED`
- FilenameAndCsvTests `INFERRED`
- validate_batch_ready_for_upload() `INFERRED`
- CandidateRegistryTests `INFERRED`
- *…and 3 more `uses` connection(s) not listed (lowest-degree first to go)*

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*