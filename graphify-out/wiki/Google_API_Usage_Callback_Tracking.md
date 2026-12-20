# Google API Usage Callback Tracking

> 12 nodes

## Key Concepts

- **generate_image_bytes()** (9 connections) — `main.py`
- **ApiUsageCallbackTests** (7 connections) — `tests/test_main.py`
- **iter_inline_images()** (4 connections) — `main.py`
- **FinalImageSelectionTests** (3 connections) — `tests/test_main.py`
- **._fake_google_types()** (3 connections) — `tests/test_main.py`
- **.test_google_metadata_reports_usage_metadata()** (3 connections) — `tests/test_main.py`
- **.test_image_generation_reports_google_usage_metadata()** (3 connections) — `tests/test_main.py`
- **.test_nano_banana_21_omits_unsupported_sampling_parameters()** (2 connections) — `tests/test_main.py`
- **.test_nano_banana_3_uses_image_output_and_supported_thinking_levels()** (2 connections) — `tests/test_main.py`
- **.test_pro_image_keeps_sampling_parameters()** (2 connections) — `tests/test_main.py`
- **.test_skips_thought_images_before_final_image()** (2 connections) — `tests/test_main.py`
- **.test_thought_only_response_does_not_return_a_draft()** (2 connections) — `tests/test_main.py`

## Relationships

- [Community 52](Community_52.md) (2 shared connections)
- [Community 6](Community_6.md) (2 shared connections)
- [Community 88](Community_88.md) (1 shared connections)
- [Community 56](Community_56.md) (1 shared connections)
- [Main Retry & Timestamp Utilities](Main_Retry_&_Timestamp_Utilities.md) (1 shared connections)
- [Community 24](Community_24.md) (1 shared connections)

## Source Files

- `main.py`
- `tests/test_main.py`

## Audit Trail

- EXTRACTED: 25 (100%)
- INFERRED: 0 (0%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*