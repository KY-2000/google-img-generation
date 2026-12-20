# Video Queue & GFlow Auth

> 84 nodes

## Key Concepts

- **VideoManagerTab** (49 connections) — `stock_pipeline/manager_video.py`
- **load_metadata_chain_config()** (27 connections) — `stock_pipeline/cli_metadata.py`
- **active_metadata_chain_ids()** (22 connections) — `stock_pipeline/cli_metadata.py`
- **validate_cdp()** (14 connections) — `stock_pipeline/manager_runtime.py`
- **.__init__()** (14 connections) — `stock_pipeline/manager_video.py`
- **.append_log()** (11 connections) — `stock_pipeline/manager_video.py`
- **Path** (11 connections)
- **._load_queue()** (9 connections) — `stock_pipeline/manager_video.py`
- **Any** (9 connections)
- **Any** (9 connections)
- **save_metadata_chain_config()** (8 connections) — `stock_pipeline/cli_metadata.py`
- **execute_video_queue_run()** (8 connections) — `stock_pipeline/manager_video.py`
- **inspect_video_queue_state()** (8 connections) — `stock_pipeline/manager_video.py`
- **._refresh_in_memory_clips()** (8 connections) — `stock_pipeline/manager_video.py`
- **.refresh_queues()** (8 connections) — `stock_pipeline/manager_video.py`
- **._selected_clip_dict()** (8 connections) — `stock_pipeline/manager_video.py`
- **.start_run()** (8 connections) — `stock_pipeline/manager_video.py`
- **save_video_queue_media_updates()** (7 connections) — `stock_pipeline/manager_video.py`
- **.refresh_metadata_chain_ui()** (7 connections) — `stock_batch_manager.py`
- **check_gflow_auth()** (7 connections) — `stock_pipeline/gflow_video.py`
- **execute_video_draft_upload_only()** (7 connections) — `stock_pipeline/manager_video.py`
- **._parse_run_settings()** (7 connections) — `stock_pipeline/manager_video.py`
- **.refresh_metadata_chain_ui()** (7 connections) — `stock_pipeline/manager_video.py`
- **.select_queue_file()** (7 connections) — `stock_pipeline/manager_video.py`
- **._sync_buttons()** (7 connections) — `stock_pipeline/manager_video.py`
- *... and 59 more nodes in this community*

## Relationships

- [Community 37](Community_37.md) (14 shared connections)
- [Community 4](Community_4.md) (11 shared connections)
- [Community 9](Community_9.md) (10 shared connections)
- [Community 10](Community_10.md) (10 shared connections)
- [Community 17](Community_17.md) (7 shared connections)
- [Desktop Manager Queue Handoff](Desktop_Manager_Queue_Handoff.md) (6 shared connections)
- [GFlow Safety & Failure Tracking](GFlow_Safety_&_Failure_Tracking.md) (4 shared connections)
- [Batch Manager Run Loop](Batch_Manager_Run_Loop.md) (4 shared connections)
- [Community 32](Community_32.md) (4 shared connections)
- [Metadata Chain Dialog UI](Metadata_Chain_Dialog_UI.md) (4 shared connections)
- [Community 1](Community_1.md) (3 shared connections)
- [Community 96](Community_96.md) (3 shared connections)

## Source Files

- `stock_batch_manager.py`
- `stock_pipeline/cli_metadata.py`
- `stock_pipeline/gflow_video.py`
- `stock_pipeline/manager_runtime.py`
- `stock_pipeline/manager_video.py`
- `tests/test_cli_metadata.py`

## Audit Trail

- EXTRACTED: 272 (94%)
- INFERRED: 18 (6%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*