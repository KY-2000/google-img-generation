# Community 22

> 24 nodes

## Key Concepts

- **inspect_video()** (12 connections) — `stock_pipeline/video_qc.py`
- **.test_example_queue_passes_dry_run_and_end_to_end_pipeline()** (9 connections) — `tests/test_gflow_video.py`
- **probe_video()** (7 connections) — `stock_pipeline/video_qc.py`
- **.test_video_draft_upload_reuses_playwright_uploader_without_file_type()** (7 connections) — `tests/test_gflow_video.py`
- **_sample_probe()** (6 connections) — `tests/test_gflow_video.py`
- **GFlowVideoResult** (5 connections) — `stock_pipeline/gflow_video.py`
- **GenerateStockVideosCLITests** (5 connections) — `tests/test_gflow_video.py`
- **_extract_probe_metrics()** (5 connections) — `stock_pipeline/video_qc.py`
- **Path** (5 connections)
- **VideoQCTests** (4 connections) — `tests/test_gflow_video.py`
- **.test_parse_frame_rate_and_allow_list()** (4 connections) — `tests/test_gflow_video.py`
- **is_allowed_fps()** (3 connections) — `stock_pipeline/video_qc.py`
- **parse_frame_rate()** (3 connections) — `stock_pipeline/video_qc.py`
- **fake_inspect()** (3 connections) — `tests/test_gflow_video.py`
- **.test_inspect_video_passes_valid_hd_and_vertical_4k()** (3 connections) — `tests/test_gflow_video.py`
- **.test_inspect_video_rejects_720p_short_audio_and_nonstandard_fps()** (3 connections) — `tests/test_gflow_video.py`
- **Any** (3 connections)
- **fake_meta()** (2 connections) — `tests/test_gflow_video.py`
- **generate()** (2 connections) — `tests/test_gflow_video.py`
- **generate()** (2 connections) — `tests/test_gflow_video.py`
- **.test_sanitize_video_metadata_tags_strips_false_orientation_4k_and_loop()** (2 connections) — `tests/test_gflow_video.py`
- **generate()** (2 connections) — `tests/test_gflow_video.py`
- **fake_prepare()** (1 connections) — `tests/test_gflow_video.py`
- **fake_sheet()** (1 connections) — `tests/test_gflow_video.py`

## Relationships

- [Community 52](Community_52.md) (15 shared connections)
- [GFlow Video Generation](GFlow_Video_Generation.md) (5 shared connections)
- [Community 10](Community_10.md) (5 shared connections)
- [Community 37](Community_37.md) (3 shared connections)
- [Community 57](Community_57.md) (1 shared connections)

## Source Files

- `stock_pipeline/gflow_video.py`
- `stock_pipeline/video_qc.py`
- `tests/test_gflow_video.py`

## Audit Trail

- EXTRACTED: 60 (94%)
- INFERRED: 4 (6%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*