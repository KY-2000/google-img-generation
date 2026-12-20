# Community 20

> 16 nodes

## Key Concepts

- **generate_local_image_bytes()** (25 connections) — `stock_pipeline/local_image_test.py`
- **LocalGenerationStopped** (7 connections) — `stock_pipeline/local_image_test.py`
- **_local_fallback_generate()** (3 connections) — `stock_pipeline/batch_manager.py`
- **stop_generation()** (3 connections) — `stock_pipeline/batch_manager.py`
- **handle_line()** (3 connections) — `stock_pipeline/local_image_test.py`
- **_retry_attn_chunk_budget()** (3 connections) — `stock_pipeline/local_image_test.py`
- **local_fallback_generate()** (2 connections) — `run_stock_pipeline.py`
- **emit_update()** (2 connections) — `stock_pipeline/local_image_test.py`
- **local_dimensions()** (2 connections) — `stock_pipeline/local_image_test.py`
- **.__init__()** (1 connections) — `stock_pipeline/local_image_test.py`
- **Lock** (1 connections)
- **Path** (1 connections)
- **RuntimeError** (1 connections)
- **Choose a tighter attention chunk budget for a one-shot CUDA-memory retry.** (1 connections) — `stock_pipeline/local_image_test.py`
- **Local sd-cli generation was stopped before completing.** (1 connections) — `stock_pipeline/local_image_test.py`
- **Run sd-cli serially under a GPU lock to render one PNG image in memory.** (1 connections) — `stock_pipeline/local_image_test.py`

## Relationships

- [Community 1](Community_1.md) (7 shared connections)
- [Community 9](Community_9.md) (4 shared connections)
- [Batch Manager Run Loop](Batch_Manager_Run_Loop.md) (3 shared connections)
- [Community 52](Community_52.md) (3 shared connections)
- [Community 56](Community_56.md) (2 shared connections)
- [Local SD-CLI Memory Budget & Retry](Local_SD-CLI_Memory_Budget_&_Retry.md) (2 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (1 shared connections)
- [Community 16](Community_16.md) (1 shared connections)
- [Community 24](Community_24.md) (1 shared connections)
- [Queue State & Asset Inspection](Queue_State_&_Asset_Inspection.md) (1 shared connections)

## Source Files

- `run_stock_pipeline.py`
- `stock_pipeline/batch_manager.py`
- `stock_pipeline/local_image_test.py`

## Audit Trail

- EXTRACTED: 36 (88%)
- INFERRED: 5 (12%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*