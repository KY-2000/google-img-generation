# Community 25

> 39 nodes

## Key Concepts

- **run_recovery()** (80 connections) — `stock_pipeline/manager_stats.py`
- **now_iso()** (28 connections) — `stock_pipeline/registry.py`
- **build_combined_batch()** (16 connections) — `stock_pipeline/managed_adobe.py`
- **reconcile_receipts()** (13 connections) — `stock_pipeline/managed_adobe.py`
- **run_asset_group()** (13 connections) — `stock_pipeline/manager_stats.py`
- **QueueState** (12 connections) — `stock_pipeline/batch_manager.py`
- **_sync_touched_queue_states()** (9 connections) — `stock_pipeline/manager_stats.py`
- **log()** (7 connections) — `stock_pipeline/manager_stats.py`
- **progress()** (7 connections) — `stock_pipeline/manager_stats.py`
- **has_generated_image()** (6 connections) — `stock_pipeline/batch_manager.py`
- **process_worker()** (6 connections) — `stock_pipeline/manager_stats.py`
- **.record_asset_event()** (6 connections) — `stock_pipeline/registry.py`
- **overview()** (5 connections) — `stock_pipeline/manager_stats.py`
- **track_image()** (5 connections) — `stock_pipeline/manager_stats.py`
- **.get()** (4 connections) — `stock_pipeline/batch_manager.py`
- **.save()** (4 connections) — `stock_pipeline/batch_manager.py`
- **file_hash()** (4 connections) — `stock_pipeline/managed_adobe.py`
- **_asset_source_meta()** (4 connections) — `stock_pipeline/manager_stats.py`
- **completed_count()** (4 connections) — `stock_pipeline/manager_stats.py`
- **finish_asset()** (4 connections) — `stock_pipeline/manager_stats.py`
- **preserve_if_deferred()** (4 connections) — `stock_pipeline/manager_stats.py`
- **drain()** (4 connections) — `stock_pipeline/manager_stats.py`
- **show_asset_stage()** (4 connections) — `stock_pipeline/manager_stats.py`
- **stop_generation()** (4 connections) — `stock_pipeline/manager_stats.py`
- **uploaded()** (4 connections) — `stock_pipeline/manager_stats.py`
- *... and 14 more nodes in this community*

## Relationships

- [Community 19](Community_19.md) (19 shared connections)
- [Community 61](Community_61.md) (15 shared connections)
- [Batch Manager Run Loop](Batch_Manager_Run_Loop.md) (13 shared connections)
- [Community 16](Community_16.md) (9 shared connections)
- [Community 37](Community_37.md) (9 shared connections)
- [Community 1](Community_1.md) (8 shared connections)
- [Community 9](Community_9.md) (7 shared connections)
- [Community 17](Community_17.md) (6 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (6 shared connections)
- [Community 57](Community_57.md) (4 shared connections)
- [Community 24](Community_24.md) (4 shared connections)
- [Community 3](Community_3.md) (4 shared connections)

## Source Files

- `stock_pipeline/batch_manager.py`
- `stock_pipeline/managed_adobe.py`
- `stock_pipeline/manager_stats.py`
- `stock_pipeline/registry.py`

## Audit Trail

- EXTRACTED: 162 (79%)
- INFERRED: 42 (21%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*