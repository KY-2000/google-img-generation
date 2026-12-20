# Stock Video Generator & GFlow Image

> 13 nodes

## Key Concepts

- **run_video_queue()** (26 connections) — `tools/generate_stock_videos.py`
- **generate_validated_video_metadata()** (14 connections) — `tools/generate_stock_videos.py`
- **normalize_and_validate_queue()** (10 connections) — `tools/generate_stock_videos.py`
- **Any** (7 connections)
- **Path** (6 connections)
- **load_video_queue()** (5 connections) — `tools/generate_stock_videos.py`
- **_resolve_reference_images()** (5 connections) — `tools/generate_stock_videos.py`
- **sanitize_video_metadata_tags()** (5 connections) — `tools/generate_stock_videos.py`
- **_resolve_optional_path()** (4 connections) — `tools/generate_stock_videos.py`
- **_build_metadata_client()** (2 connections) — `tools/generate_stock_videos.py`
- **_emit()** (1 connections) — `tools/generate_stock_videos.py`
- **Strip factually contradictory technical tags (orientation, 4K, loop) before…** (1 connections) — `tools/generate_stock_videos.py`
- **Run vision metadata on the 3-frame contact sheet and validate against Adobe…** (1 connections) — `tools/generate_stock_videos.py`

## Relationships

- [Community 1](Community_1.md) (15 shared connections)
- [Community 4](Community_4.md) (5 shared connections)
- [Queue Planner & Trends Helpers](Queue_Planner_&_Trends_Helpers.md) (5 shared connections)
- [Community 67](Community_67.md) (3 shared connections)
- [Community 69](Community_69.md) (3 shared connections)
- [Stock Metadata Schema Validation](Stock_Metadata_Schema_Validation.md) (2 shared connections)
- [Community 43](Community_43.md) (2 shared connections)
- [Community 17](Community_17.md) (2 shared connections)
- [Community 10](Community_10.md) (1 shared connections)
- [Planner & CLI Usage Integration Tests](Planner_&_CLI_Usage_Integration_Tests.md) (1 shared connections)
- [GFlow Video Generation](GFlow_Video_Generation.md) (1 shared connections)
- [Community 37](Community_37.md) (1 shared connections)

## Source Files

- `tools/generate_stock_videos.py`

## Audit Trail

- EXTRACTED: 61 (95%)
- INFERRED: 3 (5%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*