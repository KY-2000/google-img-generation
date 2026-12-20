# GFlow Video Generation

> 29 nodes

## Key Concepts

- **GFlowVideos** (20 connections) — `stock_pipeline/gflow_video.py`
- **.generate()** (12 connections) — `stock_pipeline/gflow_video.py`
- **.test_r2v_validation_args_and_selected_stop_events()** (11 connections) — `tests/test_gflow_video.py`
- **validate_video_generation_request()** (8 connections) — `stock_pipeline/gflow_video.py`
- **FlowActivityRejected** (7 connections) — `stock_pipeline/gflow_image.py`
- **.build_generation_args()** (6 connections) — `stock_pipeline/gflow_video.py`
- **._get_subcommand_help()** (5 connections) — `stock_pipeline/gflow_video.py`
- **._run_video()** (5 connections) — `stock_pipeline/gflow_video.py`
- **.test_generate_i2v_loop_upscale_and_activity_retry()** (5 connections) — `tests/test_gflow_video.py`
- **._detect_i2v_frame_flag()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._detect_out_dir_flag()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._detect_r2v_ref_flag()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._run_raw()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._run_with_activity_retry()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._wait_until()** (4 connections) — `stock_pipeline/gflow_video.py`
- **Path** (4 connections)
- **GFlowVideoRunnerTests** (3 connections) — `tests/test_gflow_video.py`
- **_find_exported_video()** (3 connections) — `stock_pipeline/gflow_video.py`
- **_extract_media_id()** (2 connections) — `stock_pipeline/gflow_video.py`
- **._error_output()** (2 connections) — `stock_pipeline/gflow_video.py`
- **.test_pre_submit_validation_guards()** (2 connections) — `tests/test_gflow_video.py`
- **fake_r2v_run()** (1 connections) — `tests/test_gflow_video.py`
- **fake_subprocess_run()** (1 connections) — `tests/test_gflow_video.py`
- **CompletedProcess** (1 connections)
- **Google Flow refused the request with HTTP 403 or unusual activity.** (1 connections) — `stock_pipeline/gflow_image.py`
- *... and 4 more nodes in this community*

## Relationships

- [Community 52](Community_52.md) (7 shared connections)
- [Community 10](Community_10.md) (7 shared connections)
- [Community 22](Community_22.md) (5 shared connections)
- [Community 1](Community_1.md) (3 shared connections)
- [Community 74](Community_74.md) (2 shared connections)
- [Video Queue & GFlow Auth](Video_Queue_&_GFlow_Auth.md) (1 shared connections)

## Source Files

- `stock_pipeline/gflow_image.py`
- `stock_pipeline/gflow_video.py`
- `tests/test_gflow_video.py`

## Audit Trail

- EXTRACTED: 70 (92%)
- INFERRED: 6 (8%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*