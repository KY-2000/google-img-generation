# Community 3

> 19 nodes

## Key Concepts

- **adopt_existing_finder_run()** (11 connections) — `stock_pipeline/manager_queues.py`
- **dreamstime_sources()** (11 connections) — `stock_pipeline/manager_queues.py`
- **import_performance_csv()** (10 connections) — `stock_pipeline/performance.py`
- **verify_asset_identity()** (9 connections) — `stock_pipeline/registry.py`
- **Any** (9 connections)
- **.import_candidate()** (7 connections) — `stock_pipeline/registry.py`
- **CandidateRegistryTests** (6 connections) — `tests/test_candidate_import.py`
- **.allocate_candidate_asset_id()** (5 connections) — `stock_pipeline/registry.py`
- **.get_candidate()** (5 connections) — `stock_pipeline/registry.py`
- **.test_import_and_allocation_are_idempotent_and_preserve_lineage()** (5 connections) — `tests/test_candidate_import.py`
- **_adobe_uploaded_indexes()** (4 connections) — `stock_pipeline/manager_queues.py`
- **asset_config()** (4 connections) — `stock_pipeline/registry.py`
- **.update_performance()** (4 connections) — `stock_pipeline/registry.py`
- **main()** (4 connections) — `tools/import_adobe_performance.py`
- **._allocate_asset_id_locked()** (3 connections) — `stock_pipeline/registry.py`
- **.setUp()** (2 connections) — `tests/test_candidate_import.py`
- **.tearDown()** (2 connections) — `tests/test_candidate_import.py`
- **Path** (1 connections)
- **Adopt an exact previously converted Finder batch without new AST IDs.** (1 connections) — `stock_pipeline/manager_queues.py`

## Relationships

- [Community 57](Community_57.md) (13 shared connections)
- [Community 16](Community_16.md) (12 shared connections)
- [Community 19](Community_19.md) (11 shared connections)
- [Community 1](Community_1.md) (9 shared connections)
- [Community 9](Community_9.md) (6 shared connections)
- [Community 14](Community_14.md) (5 shared connections)
- [Batch Manager Run Loop](Batch_Manager_Run_Loop.md) (2 shared connections)
- [Community 45](Community_45.md) (2 shared connections)
- [Community 17](Community_17.md) (1 shared connections)

## Source Files

- `stock_pipeline/manager_queues.py`
- `stock_pipeline/performance.py`
- `stock_pipeline/registry.py`
- `tests/test_candidate_import.py`
- `tools/import_adobe_performance.py`

## Audit Trail

- EXTRACTED: 64 (78%)
- INFERRED: 18 (22%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*