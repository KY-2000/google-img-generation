# Pipeline Orchestrator & Lanes

> 41 nodes

## Key Concepts

- **StockPipeline** (83 connections) — `stock_pipeline/orchestrator.py`
- **.process_asset()** (40 connections) — `stock_pipeline/orchestrator.py`
- **AssetLogger** (11 connections) — `stock_pipeline/logging.py`
- **LocalStockPipeline** (10 connections) — `stock_pipeline/manager_lanes.py`
- **._with_retries()** (8 connections) — `stock_pipeline/orchestrator.py`
- **.__init__()** (8 connections) — `stock_pipeline/orchestrator.py`
- **.event()** (7 connections) — `stock_pipeline/logging.py`
- **Any** (7 connections)
- **._get_metadata_client()** (6 connections) — `stock_pipeline/orchestrator.py`
- **._asset_dir()** (6 connections) — `stock_pipeline/orchestrator.py`
- **._emit_progress()** (6 connections) — `stock_pipeline/orchestrator.py`
- **._manifest()** (6 connections) — `stock_pipeline/orchestrator.py`
- **request_metadata()** (6 connections) — `stock_pipeline/orchestrator.py`
- **_RejectionMetadata** (5 connections) — `stock_pipeline/managed_rejections.py`
- **._get_image_client()** (5 connections) — `stock_pipeline/orchestrator.py`
- **._get_google_client()** (4 connections) — `stock_pipeline/orchestrator.py`
- **begin_image()** (4 connections) — `stock_pipeline/orchestrator.py`
- **._record_asset_event()** (4 connections) — `stock_pipeline/orchestrator.py`
- **._record_model_call()** (4 connections) — `stock_pipeline/orchestrator.py`
- **.reset_for_metadata()** (4 connections) — `stock_pipeline/registry.py`
- **.test_nano_banana_3_uses_global_vertex_client()** (4 connections) — `tests/test_batch_manager.py`
- **._resource()** (3 connections) — `stock_pipeline/orchestrator.py`
- **.__init__()** (3 connections) — `stock_pipeline/managed_rejections.py`
- **._record_usage()** (3 connections) — `stock_pipeline/orchestrator.py`
- **.refresh_manifests()** (3 connections) — `stock_pipeline/orchestrator.py`
- *... and 16 more nodes in this community*

## Relationships

- [Community 19](Community_19.md) (24 shared connections)
- [Community 1](Community_1.md) (23 shared connections)
- [Community 16](Community_16.md) (20 shared connections)
- [Community 9](Community_9.md) (11 shared connections)
- [Community 10](Community_10.md) (7 shared connections)
- [Community 14](Community_14.md) (6 shared connections)
- [Community 56](Community_56.md) (4 shared connections)
- [GFlow Multi-Profile Image Routing](GFlow_Multi-Profile_Image_Routing.md) (3 shared connections)
- [Community 4](Community_4.md) (2 shared connections)
- [Local SD-CLI Memory Budget & Retry](Local_SD-CLI_Memory_Budget_&_Retry.md) (2 shared connections)
- [Batch Manager Run Loop](Batch_Manager_Run_Loop.md) (2 shared connections)
- [Community 74](Community_74.md) (2 shared connections)

## Source Files

- `stock_pipeline/logging.py`
- `stock_pipeline/managed_rejections.py`
- `stock_pipeline/manager_lanes.py`
- `stock_pipeline/manager_stats.py`
- `stock_pipeline/orchestrator.py`
- `stock_pipeline/registry.py`
- `tests/test_batch_manager.py`

## Audit Trail

- EXTRACTED: 164 (82%)
- INFERRED: 35 (18%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*