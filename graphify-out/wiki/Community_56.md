# Community 56

> 58 nodes

## Key Concepts

- **main()** (33 connections) — `run_stock_pipeline.py`
- **UsageLedger** (15 connections) — `stock_pipeline/ai_usage.py`
- **parse_args()** (13 connections) — `run_stock_pipeline.py`
- **BigQueryBillingReconciler** (12 connections) — `stock_pipeline/billing_reconciler.py`
- **CommandUsageIntegrationTests** (11 connections) — `tests/test_run_stock_pipeline.py`
- **reconcile_usage_directory()** (9 connections) — `stock_pipeline/billing_reconciler.py`
- **BigQueryBillingReconcilerTests** (8 connections) — `tests/test_billing_reconciler.py`
- **extract_google_usage()** (8 connections) — `stock_pipeline/ai_usage.py`
- **.finalize()** (8 connections) — `stock_pipeline/ai_usage.py`
- **reconcile_ai_costs.py** (8 connections) — `reconcile_ai_costs.py`
- **reconcile_summary_file()** (7 connections) — `stock_pipeline/billing_reconciler.py`
- **._queue()** (6 connections) — `tests/test_run_stock_pipeline.py`
- **Any** (6 connections)
- **UsageLedgerTests** (5 connections) — `tests/test_ai_usage.py`
- **main()** (5 connections) — `reconcile_ai_costs.py`
- **estimate_cost_usd()** (5 connections) — `stock_pipeline/ai_usage.py`
- **.record()** (5 connections) — `stock_pipeline/ai_usage.py`
- **.test_finalize_persists_and_prints_official_billing_result()** (5 connections) — `tests/test_ai_usage.py`
- **.test_returns_pending_when_billing_rows_have_not_arrived()** (5 connections) — `tests/test_billing_reconciler.py`
- **patch** (5 connections)
- **GoogleUsageTests** (4 connections) — `tests/test_ai_usage.py`
- **parse_args()** (4 connections) — `reconcile_ai_costs.py`
- **_value()** (4 connections) — `stock_pipeline/ai_usage.py`
- **.lookup()** (4 connections) — `stock_pipeline/billing_reconciler.py`
- **resolve_bq_command()** (4 connections) — `stock_pipeline/billing_reconciler.py`
- *... and 33 more nodes in this community*

## Relationships

- [Community 57](Community_57.md) (17 shared connections)
- [Community 52](Community_52.md) (17 shared connections)
- [Community 19](Community_19.md) (4 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (4 shared connections)
- [Community 1](Community_1.md) (3 shared connections)
- [Community 6](Community_6.md) (3 shared connections)
- [Batch Manager Run Loop](Batch_Manager_Run_Loop.md) (2 shared connections)
- [Community 25](Community_25.md) (2 shared connections)
- [Community 11](Community_11.md) (2 shared connections)
- [Community 3](Community_3.md) (2 shared connections)
- [Community 78](Community_78.md) (2 shared connections)
- [Community 88](Community_88.md) (2 shared connections)

## Source Files

- `reconcile_ai_costs.py`
- `run_stock_pipeline.py`
- `stock_pipeline/ai_usage.py`
- `stock_pipeline/billing_reconciler.py`
- `tests/test_ai_usage.py`
- `tests/test_billing_reconciler.py`
- `tests/test_gflow_profiles.py`
- `tests/test_queue_planner.py`
- `tests/test_run_stock_pipeline.py`

## Audit Trail

- EXTRACTED: 156 (89%)
- INFERRED: 19 (11%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*