# Community 3

> 45 nodes

## Key Concepts

- **sample_queue()** (42 connections) — `tests/test_stock_pipeline.py`
- **sample_asset()** (34 connections) — `tests/test_stock_pipeline.py`
- **.register_queue()** (32 connections) — `stock_pipeline/registry.py`
- **.test_cli_recovery_and_gui_anti_waf_controls_and_probe_backoff_pills()** (22 connections) — `tests/test_gflow_profiles.py`
- **.test_orchestrator_only_runs_minimax_when_all_4_profiles_fail()** (13 connections) — `tests/test_gflow_profiles.py`
- **RegistryTests** (11 connections) — `tests/test_stock_pipeline.py`
- **.test_run_recovery_wires_gflow_profiles_into_gflow_client()** (11 connections) — `tests/test_gflow_profiles.py`
- **Any** (9 connections)
- **.test_failed_asset_does_not_stop_batch_and_resume_skips_completed()** (8 connections) — `tests/test_stock_pipeline.py`
- **ContractTests** (7 connections) — `tests/test_stock_pipeline.py`
- **.import_candidate()** (7 connections) — `stock_pipeline/registry.py`
- **CandidateRegistryTests** (6 connections) — `tests/test_candidate_import.py`
- **.test_allocation_is_unique_across_strategies_and_existing_assets()** (6 connections) — `tests/test_candidate_import.py`
- **CliLanesAndRecoveryWiringTests** (5 connections) — `tests/test_gflow_profiles.py`
- **._write_two_asset_queue()** (5 connections) — `tests/test_cli_metadata.py`
- **.allocate_candidate_asset_id()** (5 connections) — `stock_pipeline/registry.py`
- **.get_candidate()** (5 connections) — `stock_pipeline/registry.py`
- **.test_import_and_allocation_are_idempotent_and_preserve_lineage()** (5 connections) — `tests/test_candidate_import.py`
- **.test_run_lanes_forwards_gflow_profiles_to_cloud_lane()** (5 connections) — `tests/test_gflow_profiles.py`
- **fake_pipeline()** (5 connections) — `tests/test_gflow_profiles.py`
- **.test_conflicting_icon_definition_is_rejected_atomically()** (5 connections) — `tests/test_stock_pipeline.py`
- **.test_performance_fields_can_be_updated()** (5 connections) — `tests/test_stock_pipeline.py`
- **.test_status_transitions_are_explicit()** (5 connections) — `tests/test_stock_pipeline.py`
- **asset_config()** (4 connections) — `stock_pipeline/registry.py`
- **.update_performance()** (4 connections) — `stock_pipeline/registry.py`
- *... and 20 more nodes in this community*

## Relationships

- [Community 19](Community_19.md) (61 shared connections)
- [Community 57](Community_57.md) (20 shared connections)
- [Community 16](Community_16.md) (18 shared connections)
- [Community 1](Community_1.md) (13 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (7 shared connections)
- [Community 78](Community_78.md) (6 shared connections)
- [GFlow Safety & Failure Tracking](GFlow_Safety_&_Failure_Tracking.md) (6 shared connections)
- [Community 89](Community_89.md) (4 shared connections)
- [Community 25](Community_25.md) (4 shared connections)
- [Community 14](Community_14.md) (4 shared connections)
- [Desktop GUI Task & Log Controls](Desktop_GUI_Task_&_Log_Controls.md) (3 shared connections)
- [Community 56](Community_56.md) (2 shared connections)

## Source Files

- `stock_pipeline/registry.py`
- `tests/test_candidate_import.py`
- `tests/test_cli_metadata.py`
- `tests/test_gflow_profiles.py`
- `tests/test_stock_pipeline.py`

## Audit Trail

- EXTRACTED: 172 (72%)
- INFERRED: 66 (28%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*