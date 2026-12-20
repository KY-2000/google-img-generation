# Stock Metadata Schema Validation

> 21 nodes

## Key Concepts

- **validate_metadata()** (24 connections) — `stock_pipeline/metadata_validator.py`
- **MetadataTests** (20 connections) — `tests/test_stock_pipeline.py`
- **sample_metadata()** (15 connections) — `tests/test_stock_pipeline.py`
- **.canonicalize()** (7 connections) — `tests/test_stock_pipeline.py`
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
- **.test_user_prompt_contains_hybrid_context()** (2 connections) — `tests/test_stock_pipeline.py`
- **.test_canonical_schema_requires_35_to_49_keywords()** (1 connections) — `tests/test_stock_pipeline.py`
- **.test_metadata_v2_prompt_defines_exact_model_output_contract()** (1 connections) — `tests/test_stock_pipeline.py`

## Relationships

- [Community 87](Community_87.md) (6 shared connections)
- [Community 16](Community_16.md) (6 shared connections)
- [Community 1](Community_1.md) (4 shared connections)
- [Community 10](Community_10.md) (3 shared connections)
- [Community 37](Community_37.md) (3 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (1 shared connections)
- [Community 25](Community_25.md) (1 shared connections)
- [Community 61](Community_61.md) (1 shared connections)
- [Community 17](Community_17.md) (1 shared connections)
- [Community 4](Community_4.md) (1 shared connections)
- [Community 19](Community_19.md) (1 shared connections)

## Source Files

- `stock_pipeline/metadata_validator.py`
- `tests/test_stock_pipeline.py`

## Audit Trail

- EXTRACTED: 69 (99%)
- INFERRED: 1 (1%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*