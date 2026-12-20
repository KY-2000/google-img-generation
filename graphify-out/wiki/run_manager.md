# run_manager()

> God node · 79 connections · `stock_pipeline/batch_manager.py`

**Community:** [Batch Manager Run Loop](Batch_Manager_Run_Loop.md)

## Connections by Relation

### calls
- json `EXTRACTED`
- [Registry](Registry.md) `EXTRACTED`
- [GFlowImages](GFlowImages.md) `EXTRACTED`
- .run_batch() `EXTRACTED`
- GFlowPacing `EXTRACTED`
- .get_asset() `INFERRED`
- time `EXTRACTED`
- redactor() `EXTRACTED`
- now_iso() `EXTRACTED`
- load_metadata_chain_config() `EXTRACTED`
- discover() `EXTRACTED`
- generate_local_image_bytes() `EXTRACTED`
- runtime_queue() `EXTRACTED`
- active_metadata_chain_ids() `EXTRACTED`
- upload_dreamstime() `EXTRACTED`
- load_env_file() `EXTRACTED`
- parse_gflow_profiles() `EXTRACTED`
- build_combined_batch() `EXTRACTED`
- UsageLedger `EXTRACTED`
- uploaded_assets() `EXTRACTED`
- *…and 27 more `calls` connection(s) not listed (lowest-degree first to go)*

### contains
- batch_manager.py `EXTRACTED`
- log() `EXTRACTED`
- overview() `EXTRACTED`
- track_image() `EXTRACTED`
- refresh() `EXTRACTED`
- show_upload() `EXTRACTED`
- finish_asset() `EXTRACTED`
- uploaded() `EXTRACTED`
- run_parallel() `EXTRACTED`
- dreamstime_progress() `EXTRACTED`

### imports
- test_batch_manager.py `EXTRACTED`
- manager_lanes.py `EXTRACTED`
- test_manager_stats.py `EXTRACTED`
- test_cli_metadata.py `EXTRACTED`

### indirect_call
- checkpoint() `INFERRED`
- progress() `INFERRED`
- waiting_for_upload() `INFERRED`
- log_adobe() `INFERRED`
- stop_generation() `INFERRED`
- show_asset_stage() `INFERRED`
- _local_fallback_generate() `INFERRED`
- reserve_image() `INFERRED`
- dreamstime_log() `INFERRED`
- on_image_rate_limit() `INFERRED`
- record_model_call() `INFERRED`
- release_image_reservation() `INFERRED`

### references
- 3. 核心枢纽节点（God Nodes） `INFERRED`
- QueueSource `EXTRACTED`
- Path `EXTRACTED`
- Event `EXTRACTED`
- Lock `EXTRACTED`

### uses
- [StockPipeline](StockPipeline.md) `INFERRED`

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*