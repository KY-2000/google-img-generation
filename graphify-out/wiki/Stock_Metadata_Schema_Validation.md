# Stock Metadata Schema Validation

> 32 nodes

## Key Concepts

- **validate_metadata()** (24 connections) — `stock_pipeline/metadata_validator.py`
- **MetadataTests** (20 connections) — `tests/test_stock_pipeline.py`
- **sample_metadata()** (15 connections) — `tests/test_stock_pipeline.py`
- **FilenameAndCsvTests** (9 connections) — `tests/test_stock_pipeline.py`
- **map_upload_filename()** (8 connections) — `stock_pipeline/filenames.py`
- **.canonicalize()** (7 connections) — `tests/test_stock_pipeline.py`
- **FilenameError** (6 connections) — `stock_pipeline/filenames.py`
- **filenames.py** (6 connections) — `stock_pipeline/filenames.py`
- **.test_csv_is_built_from_structured_metadata()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_category_mismatch_is_rejected()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_empty_keywords_are_rejected()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_fenced_json_is_parsed()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_fewer_than_35_keywords_is_rejected()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_metadata_qc_rejects_noncommercial_model_assessment()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_metadata_schema_rejects_wrong_version_and_malformed_qc()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_model_output_is_enriched_with_deterministic_pipeline_fields()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_model_output_missing_required_semantic_fields_is_rejected()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_model_output_with_invalid_category_mismatch_is_rejected()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_model_output_with_malformed_qc_is_rejected()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_more_than_49_keywords_is_rejected()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_normalized_duplicate_keywords_are_rejected()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_title_over_70_is_rejected()** (3 connections) — `tests/test_stock_pipeline.py`
- **.test_valid_metadata_passes()** (3 connections) — `tests/test_stock_pipeline.py`
- **validate_unique_filenames()** (2 connections) — `stock_pipeline/filenames.py`
- **.test_filename_is_stable_and_short()** (2 connections) — `tests/test_stock_pipeline.py`
- *... and 7 more nodes in this community*

## Relationships

- [Community 1](Community_1.md) (22 shared connections)
- [Community 10](Community_10.md) (5 shared connections)
- [Community 17](Community_17.md) (3 shared connections)
- [Community 16](Community_16.md) (3 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (2 shared connections)
- [Community 9](Community_9.md) (2 shared connections)
- [Stock Video Generator & GFlow Image](Stock_Video_Generator_&_GFlow_Image.md) (2 shared connections)
- [Community 19](Community_19.md) (1 shared connections)
- [Community 6](Community_6.md) (1 shared connections)

## Source Files

- `stock_pipeline/filenames.py`
- `stock_pipeline/metadata_validator.py`
- `tests/test_stock_pipeline.py`

## Audit Trail

- EXTRACTED: 95 (97%)
- INFERRED: 3 (3%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*