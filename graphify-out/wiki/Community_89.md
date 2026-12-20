# Community 89

> 16 nodes

## Key Concepts

- **QueueIdAllocationTests** (15 connections) — `tests/test_queue_ids.py`
- **.allocate()** (11 connections) — `tests/test_queue_ids.py`
- **background()** (10 connections) — `tests/test_queue_ids.py`
- **queue()** (10 connections) — `tests/test_queue_ids.py`
- **.write()** (10 connections) — `tests/test_queue_ids.py`
- **.test_existing_numbered_json_is_unchanged_and_strict()** (8 connections) — `tests/test_queue_ids.py`
- **.test_missing_ids_are_persisted_consecutively_and_rerun_is_stable()** (8 connections) — `tests/test_queue_ids.py`
- **.test_existing_run_id_does_not_get_new_ids_if_original_was_lost()** (7 connections) — `tests/test_queue_ids.py`
- **.test_failed_atomic_write_does_not_consume_reservation()** (7 connections) — `tests/test_queue_ids.py`
- **.test_uses_highest_queue_asset_folder_candidate_and_reserved_allocator()** (7 connections) — `tests/test_queue_ids.py`
- **.allocate_asset_id()** (6 connections) — `stock_pipeline/registry.py`
- **.test_invalid_draft_is_rejected_before_allocator_changes()** (5 connections) — `tests/test_queue_ids.py`
- **.test_manual_ids_conflicting_with_another_queue_fail_even_without_db_row()** (5 connections) — `tests/test_queue_ids.py`
- **.test_partial_numbering_fails_without_modifying_file()** (5 connections) — `tests/test_queue_ids.py`
- **.test_rejects_unreadable_queue_files_for_safe_high_watermark()** (5 connections) — `tests/test_queue_ids.py`
- **.setUp()** (1 connections) — `tests/test_queue_ids.py`

## Relationships

- [Community 57](Community_57.md) (7 shared connections)
- [Community 19](Community_19.md) (7 shared connections)
- [Community 3](Community_3.md) (4 shared connections)

## Source Files

- `stock_pipeline/registry.py`
- `tests/test_queue_ids.py`

## Audit Trail

- EXTRACTED: 61 (88%)
- INFERRED: 8 (12%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*