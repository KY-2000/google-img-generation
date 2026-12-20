# GFlow Safety & Failure Tracking

> 22 nodes

## Key Concepts

- **.__init__()** (25 connections) — `stock_batch_manager.py`
- **Path** (15 connections)
- **.gflow_worker_args()** (12 connections) — `stock_batch_manager.py`
- **save_gflow_profiles_pref()** (12 connections) — `stock_batch_manager.py`
- **save_gflow_profile_switch_pref()** (9 connections) — `stock_batch_manager.py`
- **save_gflow_safety_pref()** (9 connections) — `stock_batch_manager.py`
- **load_gflow_profile_switch_pref()** (8 connections) — `stock_batch_manager.py`
- **.test_gui_and_cli_persist_and_forward_profile_rotation_cooldown()** (8 connections) — `tests/test_gflow_profiles.py`
- **load_gflow_profiles_pref()** (7 connections) — `stock_batch_manager.py`
- **load_gflow_safety_pref()** (7 connections) — `stock_batch_manager.py`
- **.test_pref_persistence_and_gui_pills_and_worker_args()** (7 connections) — `tests/test_gflow_profiles.py`
- **load_failed_selection()** (5 connections) — `stock_batch_manager.py`
- **save_failed_selection()** (5 connections) — `stock_batch_manager.py`
- **_write_gflow_profiles_store()** (5 connections) — `stock_batch_manager.py`
- **clear_failed_selection()** (4 connections) — `stock_batch_manager.py`
- **.open_commit()** (4 connections) — `stock_batch_manager.py`
- **._record_run_outcome()** (4 connections) — `stock_batch_manager.py`
- **load_gflow_fallback_pref()** (4 connections) — `stock_batch_manager.py`
- **.test_failed_run_selection_persists_and_auto_preselects_remaining_eligible_queues()** (4 connections) — `tests/test_batch_manager.py`
- **._metadata_dropdown_values()** (3 connections) — `stock_batch_manager.py`
- **resolve_preview_preselection()** (3 connections) — `stock_batch_manager.py`
- **.test_gui_loads_legacy_txt_pref_and_persisted_cooldown_on_startup()** (3 connections) — `tests/test_gflow_profiles.py`

## Relationships

- [Desktop GUI Task & Log Controls](Desktop_GUI_Task_&_Log_Controls.md) (23 shared connections)
- [Community 9](Community_9.md) (14 shared connections)
- [Desktop Manager Queue Handoff](Desktop_Manager_Queue_Handoff.md) (9 shared connections)
- [Community 3](Community_3.md) (6 shared connections)
- [Community 78](Community_78.md) (6 shared connections)
- [Video Queue & GFlow Auth](Video_Queue_&_GFlow_Auth.md) (4 shared connections)
- [Community 69](Community_69.md) (3 shared connections)
- [Community 53](Community_53.md) (2 shared connections)
- [Queue Preview Filter Controls](Queue_Preview_Filter_Controls.md) (2 shared connections)
- [Community 1](Community_1.md) (2 shared connections)
- [Planner Tab File Browsers](Planner_Tab_File_Browsers.md) (1 shared connections)
- [Desktop Cron Scheduler Tab UI](Desktop_Cron_Scheduler_Tab_UI.md) (1 shared connections)

## Source Files

- `stock_batch_manager.py`
- `tests/test_batch_manager.py`
- `tests/test_gflow_profiles.py`

## Audit Trail

- EXTRACTED: 112 (93%)
- INFERRED: 8 (7%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*