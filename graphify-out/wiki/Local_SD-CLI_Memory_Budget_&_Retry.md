# Local SD-CLI Memory Budget & Retry

> 16 nodes

## Key Concepts

- **run_sd_cli()** (10 connections) — `stock_pipeline/local_image_test.py`
- **LocalImageTestTests** (6 connections) — `tests/test_local_image_test.py`
- **.generate_local()** (6 connections) — `stock_pipeline/manager_lanes.py`
- **.test_generate_local_image_bytes_adjusts_1_to_1_budgets_and_retries_once_on_cuda_memory()** (6 connections) — `tests/test_local_image_test.py`
- **.test_local_worker_reuses_queue_prompts_and_isolates_output()** (6 connections) — `tests/test_local_image_test.py`
- **.test_reads_carriage_return_steps_and_stops_a_silent_process()** (3 connections) — `tests/test_local_image_test.py`
- **generate()** (2 connections) — `tests/test_local_image_test.py`
- **.test_preview_dimensions_keep_exact_ratio()** (2 connections) — `tests/test_local_image_test.py`
- **read_output()** (1 connections) — `stock_pipeline/local_image_test.py`
- **on_stage()** (1 connections) — `stock_pipeline/manager_lanes.py`
- **always_oom()** (1 connections) — `tests/test_local_image_test.py`
- **generic_fail()** (1 connections) — `tests/test_local_image_test.py`
- **runner()** (1 connections) — `tests/test_local_image_test.py`
- **wide_runner()** (1 connections) — `tests/test_local_image_test.py`
- **on_line()** (1 connections) — `tests/test_local_image_test.py`
- **Stream CR-delimited sampling updates and terminate promptly on Stop.** (1 connections) — `stock_pipeline/local_image_test.py`

## Relationships

- [Community 1](Community_1.md) (5 shared connections)
- [Community 52](Community_52.md) (3 shared connections)
- [Community 20](Community_20.md) (2 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (2 shared connections)
- [Community 45](Community_45.md) (2 shared connections)
- [Community 9](Community_9.md) (1 shared connections)

## Source Files

- `stock_pipeline/local_image_test.py`
- `stock_pipeline/manager_lanes.py`
- `tests/test_local_image_test.py`

## Audit Trail

- EXTRACTED: 22 (69%)
- INFERRED: 10 (31%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*