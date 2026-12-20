# Planner & CLI Usage Integration Tests

> 39 nodes

## Key Concepts

- **_copy_repo_contracts()** (25 connections) — `tests/test_queue_planner.py`
- **ManualPlannerAndGuiHandoffTests** (19 connections) — `tests/test_queue_planner.py`
- **validate_and_save_image_queue()** (19 connections) — `stock_pipeline/queue_planner.py`
- **fake_run()** (8 connections) — `tests/test_queue_planner.py`
- **QueuePlannerEndToEndTests** (7 connections) — `tests/test_queue_planner.py`
- **.test_expanded_image_types_flexible_ratios_and_non_square_icon_set()** (7 connections) — `tests/test_queue_planner.py`
- **.test_multi_icon_sets_6_and_8_generate_grid_prompts_and_validate()** (7 connections) — `tests/test_queue_planner.py`
- **.test_plan_video_queue_with_agy_cmd_brief_file_and_schema_fallback()** (7 connections) — `tests/test_queue_planner.py`
- **.test_plan_stock_queue_codex_passes_json_and_tracks_validation_retry_burn()** (6 connections) — `tests/test_cli_usage.py`
- **.test_partial_surgical_repair_locks_valid_items_and_replaces_only_colliding_slots()** (6 connections) — `tests/test_queue_planner.py`
- **.test_style_locked_remix_batch_swap_preserves_aspects_strips_old_ids_and_discovers()** (6 connections) — `tests/test_queue_planner.py`
- **_sample_video_items()** (6 connections) — `tests/test_queue_planner.py`
- **.test_default_no_long_text_guards_and_override()** (5 connections) — `tests/test_queue_planner.py`
- **.test_manual_topic_idea_draft_mode_and_web_research_guardrails()** (5 connections) — `tests/test_queue_planner.py`
- **.test_unlimited_count_auto_chunks_and_deduplicates_across_batches()** (5 connections) — `tests/test_queue_planner.py`
- **.test_plan_image_icon_set_retries_once_when_first_attempt_duplicates_history()** (5 connections) — `tests/test_queue_planner.py`
- **.test_plan_with_codex_uses_stdin_and_output_last_message()** (5 connections) — `tests/test_queue_planner.py`
- **_ensure_no_long_text_negative_prompt()** (4 connections) — `stock_pipeline/queue_planner.py`
- **_user_explicitly_requested_long_text()** (4 connections) — `stock_pipeline/queue_planner.py`
- **.test_validate_and_save_edited_image_queue_is_discoverable_by_batch_manager()** (4 connections) — `tests/test_queue_planner.py`
- **.test_icon_set_brief_prioritizes_incoming_icon_history_over_old_sqlite_rows()** (3 connections) — `tests/test_queue_planner.py`
- **.test_dry_run_prompt_cli_builds_brief_without_calling_subprocess()** (3 connections) — `tests/test_queue_planner.py`
- **fake_run()** (2 connections) — `tests/test_cli_usage.py`
- **fake_run()** (2 connections) — `tests/test_queue_planner.py`
- **fake_run()** (2 connections) — `tests/test_queue_planner.py`
- *... and 14 more nodes in this community*

## Relationships

- [Queue Planner & Trends Helpers](Queue_Planner_&_Trends_Helpers.md) (20 shared connections)
- [Community 57](Community_57.md) (11 shared connections)
- [Community 49](Community_49.md) (10 shared connections)
- [Community 96](Community_96.md) (5 shared connections)
- [Creative Style & Motion Catalogs](Creative_Style_&_Motion_Catalogs.md) (5 shared connections)
- [Community 114](Community_114.md) (4 shared connections)
- [Community 52](Community_52.md) (3 shared connections)
- [Community 0](Community_0.md) (2 shared connections)
- [Google Trends RSS Annotation](Google_Trends_RSS_Annotation.md) (1 shared connections)
- [Planner Tab File Browsers](Planner_Tab_File_Browsers.md) (1 shared connections)
- [Community 10](Community_10.md) (1 shared connections)

## Source Files

- `stock_pipeline/queue_planner.py`
- `tests/test_cli_usage.py`
- `tests/test_queue_planner.py`

## Audit Trail

- EXTRACTED: 114 (90%)
- INFERRED: 12 (10%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*