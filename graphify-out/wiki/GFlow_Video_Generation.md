# GFlow Video Generation

> 17 nodes

## Key Concepts

- **GFlowVideos** (20 connections) — `stock_pipeline/gflow_video.py`
- **FlowActivityRejected** (7 connections) — `stock_pipeline/gflow_image.py`
- **.build_generation_args()** (6 connections) — `stock_pipeline/gflow_video.py`
- **._get_subcommand_help()** (5 connections) — `stock_pipeline/gflow_video.py`
- **._run_video()** (5 connections) — `stock_pipeline/gflow_video.py`
- **._detect_i2v_frame_flag()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._detect_out_dir_flag()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._detect_r2v_ref_flag()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._run_raw()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._run_with_activity_retry()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._wait_until()** (4 connections) — `stock_pipeline/gflow_video.py`
- **._error_output()** (2 connections) — `stock_pipeline/gflow_video.py`
- **CompletedProcess** (1 connections)
- **Google Flow refused the request with HTTP 403 or unusual activity.** (1 connections) — `stock_pipeline/gflow_image.py`
- **Serialized, rate-limit-aware wrapper around `gflow video` generation and…** (1 connections) — `stock_pipeline/gflow_video.py`
- **Inspect `gflow video i2v --help` once to choose --initial-frame vs --start-…** (1 connections) — `stock_pipeline/gflow_video.py`
- **Inspect `gflow video r2v --help` once to choose --ref / --reference /…** (1 connections) — `stock_pipeline/gflow_video.py`

## Relationships

- [Community 43](Community_43.md) (7 shared connections)
- [Community 1](Community_1.md) (6 shared connections)
- [Community 74](Community_74.md) (2 shared connections)
- [Community 69](Community_69.md) (2 shared connections)
- [Stock Video Generator & GFlow Image](Stock_Video_Generator_&_GFlow_Image.md) (1 shared connections)

## Source Files

- `stock_pipeline/gflow_image.py`
- `stock_pipeline/gflow_video.py`

## Audit Trail

- EXTRACTED: 44 (96%)
- INFERRED: 2 (4%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*