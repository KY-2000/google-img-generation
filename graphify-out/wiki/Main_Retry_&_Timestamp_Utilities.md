# Main Retry & Timestamp Utilities

> 26 nodes

## Key Concepts

- **run()** (41 connections) — `main.py`
- **RunLogger** (11 connections) — `main.py`
- **run_step_with_retries()** (9 connections) — `main.py`
- **RunFlowTests** (8 connections) — `tests/test_main.py`
- **run_step_with_timing()** (8 connections) — `main.py`
- **._persist()** (7 connections) — `main.py`
- **patch** (7 connections)
- **iso_timestamp()** (6 connections) — `main.py`
- **.log_event()** (6 connections) — `main.py`
- **.finish_session()** (5 connections) — `main.py`
- **.finish_step()** (5 connections) — `main.py`
- **.start_session()** (5 connections) — `main.py`
- **Any** (5 connections)
- **save_png_from_bytes()** (4 connections) — `main.py`
- **round_duration()** (4 connections) — `main.py`
- **.finish_run()** (4 connections) — `main.py`
- **.__init__()** (4 connections) — `main.py`
- **is_retryable_error()** (3 connections) — `main.py`
- **.test_run_can_skip_background_removal_and_use_original_image_filenames()** (3 connections) — `tests/test_main.py`
- **.test_run_generates_multiple_images_sequentially()** (3 connections) — `tests/test_main.py`
- **.test_run_retries_retryable_image_generation_errors_and_logs_wait_time()** (3 connections) — `tests/test_main.py`
- **.test_run_uses_google_api_key_mode_when_selected()** (3 connections) — `tests/test_main.py`
- **.test_run_uses_nim_client_for_metadata_when_selected()** (3 connections) — `tests/test_main.py`
- **.test_run_uses_openrouter_client_for_metadata_when_selected()** (3 connections) — `tests/test_main.py`
- **.test_run_writes_text_and_json_session_logs()** (3 connections) — `tests/test_main.py`
- *... and 1 more nodes in this community*

## Relationships

- [Community 24](Community_24.md) (14 shared connections)
- [Community 6](Community_6.md) (10 shared connections)
- [Community 17](Community_17.md) (3 shared connections)
- [Community 11](Community_11.md) (3 shared connections)
- [Community 88](Community_88.md) (2 shared connections)
- [Community 97](Community_97.md) (2 shared connections)
- [Community 52](Community_52.md) (1 shared connections)
- [Google API Usage Callback Tracking](Google_API_Usage_Callback_Tracking.md) (1 shared connections)
- [Community 93](Community_93.md) (1 shared connections)
- [Community 1](Community_1.md) (1 shared connections)

## Source Files

- `main.py`
- `tests/test_main.py`

## Audit Trail

- EXTRACTED: 93 (92%)
- INFERRED: 8 (8%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*