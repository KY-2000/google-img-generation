# run_recovery()

> God node · 80 connections · `stock_pipeline/manager_stats.py`

**Community:** [Community 25](Community_25.md)

## Connections by Relation

### calls
- json `EXTRACTED`
- [Registry](Registry.md) `EXTRACTED`
- [GFlowImages](GFlowImages.md) `EXTRACTED`
- GFlowPacing `EXTRACTED`
- .get_asset() `INFERRED`
- time `EXTRACTED`
- worker() `EXTRACTED`
- redactor() `EXTRACTED`
- now_iso() `EXTRACTED`
- load_metadata_chain_config() `EXTRACTED`
- generate_local_image_bytes() `EXTRACTED`
- .test_recovery_modes_images_metadata_uploads_step_by_step() `EXTRACTED`
- upload_dreamstime() `EXTRACTED`
- active_metadata_chain_ids() `EXTRACTED`
- load_env_file() `EXTRACTED`
- .test_cli_recovery_and_gui_anti_waf_controls_and_probe_backoff_pills() `EXTRACTED`
- parse_gflow_profiles() `EXTRACTED`
- .test_recovery_mode_all_end_to_end() `EXTRACTED`
- build_combined_batch() `EXTRACTED`
- .test_retry_uploads_excludes_metadata_that_still_fails_after_regeneration() `EXTRACTED`
- *…and 31 more `calls` connection(s) not listed (lowest-degree first to go)*

### contains
- manager_stats.py `EXTRACTED`
- run_asset_group() `EXTRACTED`
- log() `EXTRACTED`
- overview() `EXTRACTED`
- track_image() `EXTRACTED`
- uploaded() `EXTRACTED`
- completed_count() `EXTRACTED`
- preserve_if_deferred() `EXTRACTED`
- finish_asset() `EXTRACTED`
- show_upload() `EXTRACTED`

### imports
- stock_batch_manager.py `EXTRACTED`
- test_manager_stats.py `EXTRACTED`

### indirect_call
- progress() `INFERRED`
- stop_generation() `INFERRED`
- show_asset_stage() `INFERRED`
- dreamstime_progress() `INFERRED`
- log_adobe() `INFERRED`
- _local_fallback_generate() `INFERRED`
- make_local_pipeline() `INFERRED`
- dreamstime_log() `INFERRED`
- reserve_image() `INFERRED`
- release_image_reservation() `INFERRED`
- on_image_rate_limit() `INFERRED`
- record_model_call() `INFERRED`

### rationale_for
- Run targeted recovery for failed images, failed metadata, pending uploads, or… `EXTRACTED`

### references
- 3. 核心枢纽节点（God Nodes） `INFERRED`
- Path `EXTRACTED`
- Event `EXTRACTED`

### uses
- [StockPipeline](StockPipeline.md) `INFERRED`

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*