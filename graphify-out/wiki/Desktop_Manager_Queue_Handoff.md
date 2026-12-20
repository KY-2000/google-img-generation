# Desktop Manager Queue Handoff

> 17 nodes

## Key Concepts

- **.start_recovery()** (17 connections) — `stock_batch_manager.py`
- **.refresh_generation_entries()** (14 connections) — `stock_batch_manager.py`
- **.start()** (14 connections) — `stock_batch_manager.py`
- **.refresh_start_button()** (13 connections) — `stock_batch_manager.py`
- **.launch_worker()** (11 connections) — `stock_batch_manager.py`
- **.reset_asset_cards()** (9 connections) — `stock_batch_manager.py`
- **.handoff_planned_queue()** (7 connections) — `stock_batch_manager.py`
- **.test_local_production_can_be_selected_directly_for_the_next_task()** (7 connections) — `tests/test_batch_manager.py`
- **.can_append_task()** (5 connections) — `stock_batch_manager.py`
- **.choose_image_model()** (5 connections) — `stock_batch_manager.py`
- **.select_test_mode()** (5 connections) — `stock_batch_manager.py`
- **.test_desktop_tab_renders_switches_ranges_and_launches_live_recovery()** (5 connections) — `tests/test_manager_stats.py`
- **.refresh_route()** (4 connections) — `stock_batch_manager.py`
- **.set_commit()** (4 connections) — `stock_batch_manager.py`
- **close_window()** (2 connections) — `tests/test_batch_manager.py`
- **fake_thread()** (2 connections) — `tests/test_manager_stats.py`
- **start()** (1 connections) — `tests/test_manager_stats.py`

## Relationships

- [Desktop GUI Task & Log Controls](Desktop_GUI_Task_&_Log_Controls.md) (28 shared connections)
- [GFlow Safety & Failure Tracking](GFlow_Safety_&_Failure_Tracking.md) (9 shared connections)
- [Video Queue & GFlow Auth](Video_Queue_&_GFlow_Auth.md) (6 shared connections)
- [Community 100](Community_100.md) (5 shared connections)
- [Community 59](Community_59.md) (5 shared connections)
- [Community 53](Community_53.md) (2 shared connections)
- [Community 1](Community_1.md) (1 shared connections)
- [Community 9](Community_9.md) (1 shared connections)
- [Desktop Progress Panel Widget](Desktop_Progress_Panel_Widget.md) (1 shared connections)
- [Community 69](Community_69.md) (1 shared connections)
- [Community 43](Community_43.md) (1 shared connections)
- [Community 19](Community_19.md) (1 shared connections)

## Source Files

- `stock_batch_manager.py`
- `tests/test_batch_manager.py`
- `tests/test_manager_stats.py`

## Audit Trail

- EXTRACTED: 82 (88%)
- INFERRED: 11 (12%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*