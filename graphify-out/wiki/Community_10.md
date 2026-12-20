# Community 10

> 22 nodes

## Key Concepts

- **generate_stock_videos.py** (52 connections) — `tools/generate_stock_videos.py`
- **run_video_queue()** (26 connections) — `tools/generate_stock_videos.py`
- **generate_validated_video_metadata()** (14 connections) — `tools/generate_stock_videos.py`
- **GFlowVideoPacing** (12 connections) — `stock_pipeline/gflow_video.py`
- **normalize_and_validate_queue()** (10 connections) — `tools/generate_stock_videos.py`
- **expand_metadata_chain_routes()** (7 connections) — `stock_pipeline/cli_metadata.py`
- **Any** (7 connections)
- **Path** (6 connections)
- **load_video_queue()** (5 connections) — `tools/generate_stock_videos.py`
- **_resolve_reference_images()** (5 connections) — `tools/generate_stock_videos.py`
- **sanitize_video_metadata_tags()** (5 connections) — `tools/generate_stock_videos.py`
- **_resolve_optional_path()** (4 connections) — `tools/generate_stock_videos.py`
- **nearest_allowed_fps()** (4 connections) — `stock_pipeline/video_qc.py`
- **main()** (4 connections) — `tools/generate_stock_videos.py`
- **parse_args()** (3 connections) — `tools/generate_stock_videos.py`
- **_build_metadata_client()** (2 connections) — `tools/generate_stock_videos.py`
- **.__post_init__()** (1 connections) — `stock_pipeline/gflow_video.py`
- **_emit()** (1 connections) — `tools/generate_stock_videos.py`
- **Expand high-level ordered step IDs into concrete `(provider, model)` routes.** (1 connections) — `stock_pipeline/cli_metadata.py`
- **Minimal end-to-end Adobe Stock video production runner powered by gflow-cli.** (1 connections) — `tools/generate_stock_videos.py`
- **Strip factually contradictory technical tags (orientation, 4K, loop) before…** (1 connections) — `tools/generate_stock_videos.py`
- **Run vision metadata on the 3-frame contact sheet and validate against Adobe…** (1 connections) — `tools/generate_stock_videos.py`

## Relationships

- [Community 52](Community_52.md) (11 shared connections)
- [Video Queue & GFlow Auth](Video_Queue_&_GFlow_Auth.md) (10 shared connections)
- [Community 37](Community_37.md) (9 shared connections)
- [GFlow Video Generation](GFlow_Video_Generation.md) (7 shared connections)
- [Community 1](Community_1.md) (6 shared connections)
- [Community 22](Community_22.md) (5 shared connections)
- [Community 87](Community_87.md) (5 shared connections)
- [Community 4](Community_4.md) (4 shared connections)
- [Community 57](Community_57.md) (4 shared connections)
- [Community 0](Community_0.md) (4 shared connections)
- [Stock Metadata Schema Validation](Stock_Metadata_Schema_Validation.md) (3 shared connections)
- [Queue Planner & Trends Helpers](Queue_Planner_&_Trends_Helpers.md) (3 shared connections)

## Source Files

- `stock_pipeline/cli_metadata.py`
- `stock_pipeline/gflow_video.py`
- `stock_pipeline/video_qc.py`
- `tools/generate_stock_videos.py`

## Audit Trail

- EXTRACTED: 122 (96%)
- INFERRED: 5 (4%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*