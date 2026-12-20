# Community 69

> 13 nodes

## Key Concepts

- **GFlowVideoPacing** (12 connections) — `stock_pipeline/gflow_video.py`
- **execute_video_queue_run()** (8 connections) — `stock_pipeline/manager_video.py`
- **.test_generate_i2v_loop_upscale_and_activity_retry()** (5 connections) — `tests/test_gflow_video.py`
- **_worker()** (4 connections) — `stock_pipeline/manager_video.py`
- **main()** (4 connections) — `tools/generate_stock_videos.py`
- **GFlowVideoRunnerTests** (3 connections) — `tests/test_gflow_video.py`
- **.__init__()** (3 connections) — `stock_pipeline/gflow_video.py`
- **.test_pre_submit_validation_guards()** (2 connections) — `tests/test_gflow_video.py`
- **.__post_init__()** (1 connections) — `stock_pipeline/gflow_video.py`
- **emit_event()** (1 connections) — `stock_pipeline/manager_video.py`
- **emit_log()** (1 connections) — `stock_pipeline/manager_video.py`
- **fake_subprocess_run()** (1 connections) — `tests/test_gflow_video.py`
- **Run gflow-cli video generation + QC + metadata + optional Adobe draft upload.** (1 connections) — `stock_pipeline/manager_video.py`

## Relationships

- [Video Queue & GFlow Auth](Video_Queue_&_GFlow_Auth.md) (6 shared connections)
- [Community 1](Community_1.md) (5 shared connections)
- [Community 43](Community_43.md) (3 shared connections)
- [Community 4](Community_4.md) (3 shared connections)
- [Stock Video Generator & GFlow Image](Stock_Video_Generator_&_GFlow_Image.md) (3 shared connections)
- [GFlow Video Generation](GFlow_Video_Generation.md) (2 shared connections)

## Source Files

- `stock_pipeline/gflow_video.py`
- `stock_pipeline/manager_video.py`
- `tests/test_gflow_video.py`
- `tools/generate_stock_videos.py`

## Audit Trail

- EXTRACTED: 26 (76%)
- INFERRED: 8 (24%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*