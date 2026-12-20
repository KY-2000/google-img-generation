# Graph Report - google-img-generation  (2026-12-21)

## Corpus Check
- 139 files · ~226,402 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: (none) 3, .csv 1, .ico 1)

## Summary
- 2782 nodes · 8860 edges · 114 communities (87 shown, 27 thin omitted)
- Extraction: 92% EXTRACTED · 8% INFERRED · 0% AMBIGUOUS · INFERRED: 712 edges (avg confidence: 0.86)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `23c17049`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- cli_usage.py
- batch_manager.py
- Video Queue & GFlow Auth
- sample_queue
- cli_metadata.py
- test_skill_rules.py
- main.py
- Queue Planner & Trends Helpers
- GFlow Video Generation
- stock_batch_manager.py
- generate_stock_videos.py
- xhs_wallpaper_workflow.py
- Batch Manager & Pipeline Docs
- CLI Model Discovery & Prefs
- ManagerTests
- XHS Playwright Downloader
- sample_model_metadata
- managed_dreamstime.py
- Pipeline Orchestrator & Lanes
- Registry
- generate_local_image_bytes
- Desktop GUI Task & Log Controls
- inspect_video
- Planner Tab File Browsers
- Path
- run_recovery
- Prompt Templates & Dreamstime Taxonomy
- Creative Style & Motion Catalogs
- .collect
- audit_2d_queue.py
- Adobe Rejections to Dreamstime
- Windows Task Scheduler Backend
- CronJob
- Planner & CLI Usage Integration Tests
- Repository Rules & Project READMEs
- GFlow Multi-Profile Image Routing
- Desktop Cron Scheduler Tab UI
- manager_video.py
- Metadata Chain Dialog UI
- Google Trends RSS Annotation
- Main Retry & Timestamp Utilities
- OS Scheduler Backend Interface
- ManagerTests
- Adobe Stock Playwright Uploader
- run_lanes
- Batch Manager Run Loop
- Stock Stylized JSON Queue Production Rules (`KY-2000/google-img-generation`)
- GoogleTrendsCollector
- execute_manual_plan
- Adobe Rejected Dreamstime Playwright
- Stock Metadata Schema Validation
- pathlib
- StatsRecoveryTab
- .start_planning
- GFlow Safety & Failure Tracking
- main
- manager_queues.py
- Desktop Manager Queue Handoff
- .test_add_from_idle_preview_starts_first_task_after_worker_exits
- Queue Preview Filter Controls
- collect_statistics
- Adobe Managed Upload & Draft Adapter
- parse_gflow_generation_output
- Metadata Fallback & Dreamstime Recovery
- Desktop Progress Panel Widget
- preview_queues
- GFlow Profile Project Resolution
- new_run_dir
- .generate
- Local SD-CLI Memory Budget & Retry
- Agy & Codex Planner Invocation
- Generated Image Gallery Widget
- ._run
- Any
- Google API Usage Callback Tracking
- parse_gflow_profiles
- _arg_value
- Windows Edge File Permission Helper
- Node Package & Playwright Manifest
- Dreamstime Upload History Scraper
- read_gflow_profile_cooldowns
- compact_trends_reports
- run_batch
- 3. 核心枢纽节点（God Nodes）
- stock-2d-json-rules
- metadata_validator.py
- parse_args
- QueueIdAllocationTests
- candidate
- Windows Forms Manager Launcher
- .test_scan_all_cli_models_persists_detects_new_models_and_builds_ui_choices
- save_metadata_outputs
- Cron Scheduler GUI CRUD Tests
- plan_stock_queue.py
- OutputLayoutTests
- Daily Stock Pipeline PowerShell Runner
- confirm
- FakeRateLimitError
- .set
- .test_gflow_resumes_after_upscale_failure_and_cooldown
- .test_research_modes_fresh_vs_remix_validation_and_runner
- .test_image_429_stops_queued_assets_and_resume_reuses_active_success
- _StubDataFrame
- _assemble_and_validate_image_queue
- XhsWorkflowTests

## God Nodes (most connected - your core abstractions)
1. `Registry` - 143 edges
2. `ManagerTests` - 102 edges
3. `Desktop` - 86 edges
4. `StockPipeline` - 80 edges
5. `run_recovery()` - 80 edges
6. `run_manager()` - 79 edges
7. `PlannerTab` - 71 edges
8. `plan_stock_queue()` - 69 edges
9. `GFlowImages` - 66 edges
10. `sample_model_metadata()` - 55 edges

## Surprising Connections (you probably didn't know these)
- `3. Designer 4-Icon-Per-Image Queue Standard` --references--> `prepare_queue_asset_ids()`  [INFERRED]
  .agents/skills/stock-2d-json-rules/SKILL.md → stock_pipeline/queue_ids.py
- `3. 核心枢纽节点（God Nodes）` --references--> `CronJob`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/cron_scheduler.py
- `3. 核心枢纽节点（God Nodes）` --references--> `plan_stock_queue()`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/queue_planner.py
- `3. 核心枢纽节点（God Nodes）` --references--> `StockPipeline`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/orchestrator.py
- `3. 核心枢纽节点（God Nodes）` --references--> `run_recovery()`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/manager_stats.py

## Import Cycles
- None detected.

## Hyperedges (group relationships)
- **Human-in-the-Loop Draft-Only Submission Safety Gate** — docs_adobe_stock_batch_manager_receipt_draft_recovery, docs_adobe_stock_batch_manager_scheduled_cron_jobs, docs_adobe_stock_batch_manager_adobe_rejects_transfer, docs_stock_icon_pipeline_v1_staging_and_draft_upload, docs_superpowers_plans_2026_09_04_adobe_rejected_to_dreamstime_cdp_preparer [EXTRACTED 1.00]
- **End-to-End Adobe Stock Icon Queue Production & Draft Upload Pipeline** — agents_designer4iconqueuestandard, agents_dedupvalidationgate, readme_astidallocator, readme_stockiconpipelinev1, readme_batchmanager, readme_adobeuploaddraftgate [EXTRACTED 1.00]
- **Xiaohongshu to Adobe Stock Automated Wallpaper Pipeline** — readme_xhsdownloadplaywright, readme_xhswallpaperworkflow, readme_vertexaiauth, readme_adobeuploaddraftgate [EXTRACTED 1.00]
- **Icon Set Plan-Render-Tag Prompt Pipeline** — config_prompts_planner_image_icon_set_v1_prompt, config_prompts_image_prompt_v1_template, config_prompts_metadata_v2_prompt [INFERRED 0.85]
- **Multi-Provider Vision Metadata & Fallback Ecosystem** — docs_superpowers_plans_2026_04_07_nim_metadata_provider_nim_branch, docs_superpowers_plans_2026_04_13_compare_metadata_models_side_by_side_eval, docs_superpowers_plans_2026_06_02_xhs_wallpaper_agent_automation_vertex_only_policy, docs_adobe_stock_batch_manager_nim_metadata_chain, docs_plans_2026_08_22_stock_icon_pipeline_v1_contracts_prompts [INFERRED 0.85]
- **Trend-Driven Stock Topic Planner Family** — config_prompts_planner_image_commercial_bg_v1_prompt, config_prompts_planner_image_icon_set_v1_prompt, config_prompts_planner_video_v1_prompt [INFERRED 0.85]
- **Visual-First Multimodal Grounding Prompts** — prompts_adobe_stock_metadata_system_prompt_engine, config_prompts_metadata_v2_prompt, config_prompts_video_metadata_v1_prompt, prompts_xhs_wallpaper_reverse_prompt_system_prompt_engine [INFERRED 0.85]
- **Adobe Stock Metadata Generation & Bulk CSV Export Contract** — category_code_adobestocktaxonomy, csv_format_adobestockspec, readme_singleimagecli, readme_stockiconpipelinev1, readme_xhswallpaperworkflow [INFERRED 0.95]
- **SQLite-Backed Idempotent Asset Allocation & Resume Flow** — docs_stock_icon_pipeline_v1_asset_lifecycle, docs_commercial_backgrounds_persistence_migration, docs_superpowers_plans_2026_08_31_finder_candidate_conversion_atomic_lineage, docs_plans_2026_08_22_stock_icon_pipeline_v1_registry_qc_staging, docs_adobe_stock_batch_manager_git_sync_safety [INFERRED 0.95]

## Communities (114 total, 27 thin omitted)

### Community 0 - "cli_usage.py"
Cohesion: 0.06
Nodes (49): _record_cli_metadata_usage(), _accumulate_bucket(), _aggregate_records_by_window(), _new_group(), append_project_ledger(), _as_float(), _as_int(), build_usage_summary() (+41 more)

### Community 1 - "batch_manager.py"
Cohesion: 0.06
Nodes (18): describe_gflow_route_hint(), FlowSubmitUncertain, GFlowDeferred, is_flow_403_or_activity_rejection(), parse_gflow_profiles(), resolve_gflow_model_name(), generate_original_image(), save_original_image() (+10 more)

### Community 2 - "Video Queue & GFlow Auth"
Cohesion: 0.05
Nodes (21): active_metadata_chain_ids(), default_metadata_chain_config(), load_metadata_chain_config(), normalize_metadata_chain_config(), save_metadata_chain_config(), check_gflow_auth(), _discover_gflow_executable(), validate_cdp() (+13 more)

### Community 3 - "sample_queue"
Cohesion: 0.08
Nodes (10): asset_config(), CandidateRegistryTests, CliLanesAndRecoveryWiringTests, fake_pipeline(), fake_pipeline(), OrchestratorMultiProfileFallbackTests, ContractTests, RegistryTests (+2 more)

### Community 4 - "cli_metadata.py"
Cohesion: 0.14
Nodes (10): CliMetadataError, _extract_metadata_json_string(), generate_agy_cli_metadata_text(), generate_codex_cli_metadata_text(), _looks_unavailable_error(), _prepare_cli_vision_image(), _workspace_relative_or_abs(), build_metadata_user_prompt() (+2 more)

### Community 5 - "test_skill_rules.py"
Cohesion: 0.14
Nodes (14): audit_prompt_with_skill(), audit_queue_file_with_skill(), load_skill_audit_module(), load_skill_style_catalog(), load_skill_trends_keywords(), load_skill_visual_style_entries(), resolve_skill_style_catalog_path(), resolve_skill_trends_keywords_file() (+6 more)

### Community 6 - "main.py"
Cohesion: 0.12
Nodes (21): build_ffmpeg_command(), build_metadata_user_prompt(), build_nim_metadata_client(), build_nim_metadata_payload(), build_nim_metadata_preview(), build_openrouter_metadata_payload(), build_rembg_output_path(), create_temp_png_path() (+13 more)

### Community 7 - "Queue Planner & Trends Helpers"
Cohesion: 0.08
Nodes (39): should_relax_cartoon_animal_avoid(), _apply_planner_filename_prefix(), _assemble_and_validate_video_queue(), _build_inline_prompt(), build_planner_output_schema(), collect_image_history(), _add(), collect_video_history() (+31 more)

### Community 8 - "GFlow Video Generation"
Cohesion: 0.13
Nodes (6): FlowActivityRejected, _extract_media_id(), _find_exported_video(), GFlowVideos, validate_video_generation_request(), GFlowVideoRunnerTests

### Community 9 - "stock_batch_manager.py"
Cohesion: 0.07
Nodes (24): push(), connect(), log(), main(), validate_test_queue(), write_report(), configured_local_image_models(), snapshot_baseline() (+16 more)

### Community 10 - "generate_stock_videos.py"
Cohesion: 0.19
Nodes (13): expand_metadata_chain_routes(), GFlowVideoPacing, nearest_allowed_fps(), _build_metadata_client(), generate_validated_video_metadata(), load_video_queue(), main(), normalize_and_validate_queue() (+5 more)

### Community 11 - "xhs_wallpaper_workflow.py"
Cohesion: 0.10
Nodes (30): build_openrouter_metadata_client(), save_text_output(), XhsConfigTests, XhsInputTests, XhsPromptTests, main(), parse_args(), build_chat_prompt_payload() (+22 more)

### Community 12 - "Batch Manager & Pipeline Docs"
Cohesion: 0.06
Nodes (26): Adobe Stock Batch Manager Guide, Batch Manager Adobe Rejects to Dreamstime Workflow, Adobe Stock Batch Manager Desktop Front End, Dreamstime FTP & Uploads History Verification, Cloud, Local MiniMax H3 & Dual-Route Production, Sequential Multi-Platform Run Queue & Offline Test Mode, Cross-Platform Scheduled Cron Jobs, H-Drive Output Directory Junction Migration (+18 more)

### Community 13 - "CLI Model Discovery & Prefs"
Cohesion: 0.13
Nodes (25): _dedupe_models(), default_planner_cli_prefs(), _default_tool_state(), get_cli_model_choices(), _load_agy_plugin_catalog_fallback(), load_cli_models_state(), normalize_cli_effort(), _normalize_display_to_agy_slug() (+17 more)

### Community 15 - "XHS Playwright Downloader"
Cohesion: 0.12
Nodes (41): actionCooldown(), assertNoPlatformWarning(), changedValidFolders(), chooseAllLoadedNotes(), clickByText(), clickFirstVisible(), clickLikelyDownloaderFloatingButton(), clickOptionLike() (+33 more)

### Community 16 - "sample_model_metadata"
Cohesion: 0.09
Nodes (29): MetadataChainFallbackPipelineTests, fake_meta(), fake_video_meta(), _png_bytes(), StatisticsAndRecoveryTests, fake_pipeline(), fake_gen(), fake_meta() (+21 more)

### Community 17 - "managed_dreamstime.py"
Cohesion: 0.09
Nodes (31): simulate_upload_progress(), log_stage(), simulated_history_progress(), simulated_reader(), format_auto_chain_dropdown_label(), format_metadata_chain_short(), _check_history(), DreamstimeJpegRejected (+23 more)

### Community 18 - "Pipeline Orchestrator & Lanes"
Cohesion: 0.09
Nodes (8): local_command(), AssetLogger, _RejectionMetadata, LocalStockPipeline, make_local_pipeline(), StockPipeline, begin_image(), request_metadata()

### Community 19 - "Registry"
Cohesion: 0.08
Nodes (13): mark_batch_uploaded_draft(), process_batch(), process_one_asset(), Registry, stage_ready_assets(), DesktopStatsTabUITests, PerformanceImportTests, CommercialBackgroundTests (+5 more)

### Community 20 - "generate_local_image_bytes"
Cohesion: 0.15
Nodes (7): local_fallback_generate(), generate_local_image_bytes(), emit_update(), handle_line(), local_dimensions(), LocalGenerationStopped, _retry_attn_chunk_budget()

### Community 21 - "Desktop GUI Task & Log Controls"
Cohesion: 0.10
Nodes (4): Desktop, _on_saved(), _on_scanned(), save_gflow_fallback_pref()

### Community 22 - "inspect_video"
Cohesion: 0.13
Nodes (14): GFlowVideoResult, _extract_probe_metrics(), inspect_video(), is_allowed_fps(), parse_frame_rate(), probe_video(), GenerateStockVideosCLITests, fake_inspect() (+6 more)

### Community 24 - "Path"
Cohesion: 0.13
Nodes (25): build_metadata_client(), main(), parse_args(), build_client(), build_gemini_developer_client(), build_global_vertex_client(), build_google_client(), create_run_output_dir() (+17 more)

### Community 25 - "run_recovery"
Cohesion: 0.11
Nodes (27): has_generated_image(), QueueState, build_combined_batch(), file_hash(), reconcile_receipts(), _asset_source_meta(), run_recovery(), completed_count() (+19 more)

### Community 26 - "Prompt Templates & Dreamstime Taxonomy"
Cohesion: 0.08
Nodes (19): Dreamstime Holidays Categories, Dreamstime Illustrations & Clipart Categories, Dreamstime Category Taxonomy, Dreamstime Web Design Graphics Categories, Icon Set Image Prompt Template v1, Image Metadata & Boolean QC JSON Schema, Adobe Stock Image Metadata Prompt v2, Commercial Background Queue Item Schema (+11 more)

### Community 27 - "Creative Style & Motion Catalogs"
Cohesion: 0.15
Nodes (16): build_creative_guidance(), format_catalog_listing(), format_preset_label(), get_camera_motion_choices(), get_subject_motion_choices(), get_visual_style_choices(), load_camera_motions_catalog(), load_visual_styles_catalog() (+8 more)

### Community 29 - "audit_2d_queue.py"
Cohesion: 0.29
Nodes (9): audit_dedup_against_repo(), audit_prompt_pair(), audit_queue_file(), audit_style_catalog(), extract_asset_icons(), jaccard(), main(), normalize_fingerprint() (+1 more)

### Community 30 - "Adobe Rejections to Dreamstime"
Cohesion: 0.14
Nodes (13): AdobeRejection, build_dreamstime_row(), LocalAsset, parse_adobe_rejections(), prepare_manifest(), resolve_local_asset(), stage_manifest_images(), DreamstimeRejectionTests (+5 more)

### Community 31 - "Windows Task Scheduler Backend"
Cohesion: 0.23
Nodes (9): build_windows_list_script(), build_windows_register_script(), build_windows_unregister_script(), _default_run_cmd(), _ps_encoded_command(), _ps_single_quote(), windows_task_name(), WindowsTaskSchedulerBackend (+1 more)

### Community 32 - "CronJob"
Cohesion: 0.12
Nodes (21): _default_subprocess_run(), _load_saved_gflow_prefs(), resolve_generation_dispatch(), resolve_target_platforms(), run_cron_job(), log(), compute_next_run(), CronJob (+13 more)

### Community 33 - "Planner & CLI Usage Integration Tests"
Cohesion: 0.09
Nodes (14): _ensure_no_long_text_negative_prompt(), _user_explicitly_requested_long_text(), validate_and_save_image_queue(), fake_run(), _copy_repo_contracts(), ManualPlannerAndGuiHandoffTests, fake_run(), fake_run() (+6 more)

### Community 34 - "Repository Rules & Project READMEs"
Cohesion: 0.16
Nodes (18): Designer 4-Icon-Per-Image Queue Standard (Route A), AGENTS.md Repository Production Rules, Adobe Stock 21-Category Numeric Taxonomy (category-code.txt), Adobe Stock Bulk Metadata CSV Specification (csv-format.txt), READMD_zh.md Legacy Chinese CLI Guide, Legacy Vertex AI API Key Env Var (GOOGLE_API_KEY), Adobe Rejected Assets to Dreamstime Workflow, Adobe Stock Batch Manager (Windows) (+10 more)

### Community 35 - "GFlow Multi-Profile Image Routing"
Cohesion: 0.14
Nodes (4): _compact_error(), GFlowImages, _build_t2i_args(), _exec_t2i()

### Community 36 - "Desktop Cron Scheduler Tab UI"
Cohesion: 0.12
Nodes (4): new_job_id(), parse_times(), CronSchedulerTab, _reverse_map()

### Community 37 - "manager_video.py"
Cohesion: 0.11
Nodes (15): build_adobe_csv(), read_adobe_csv(), validate_csv_images(), validate_csv_videos(), build_upload_command(), upload_draft(), upload_video_draft(), validate_batch_ready_for_upload() (+7 more)

### Community 38 - "Metadata Chain Dialog UI"
Cohesion: 0.17
Nodes (16): open_metadata_chain_dialog(), _apply_preset(), _move(), _on_tree_click(), _populate_cli_model_pickers(), _refresh(), _run_model_scan(), _worker() (+8 more)

### Community 40 - "Google Trends RSS Annotation"
Cohesion: 0.11
Nodes (12): annotate_rss_items(), batch_keywords(), _child_text(), classify_rss_item(), is_rate_limit_error(), _local_tag(), now_kl(), now_kl_stamp() (+4 more)

### Community 41 - "Main Retry & Timestamp Utilities"
Cohesion: 0.19
Nodes (9): is_retryable_error(), iso_timestamp(), round_duration(), run(), run_step_with_retries(), run_step_with_timing(), RunLogger, save_png_from_bytes() (+1 more)

### Community 42 - "OS Scheduler Backend Interface"
Cohesion: 0.12
Nodes (12): BaseOSchedulerBackend, build_linux_cron_lines(), build_macos_plist_dict(), get_os_scheduler_backend(), LinuxCrontabBackend, macos_agent_label(), MacOSLaunchdBackend, merge_linux_crontab() (+4 more)

### Community 44 - "Adobe Stock Playwright Uploader"
Cohesion: 0.16
Nodes (22): playwright, clickFirstVisible(), ensureCheckbox(), imageUploadTransport(), loadPlaywright(), main(), makeLogger(), nextRunDir() (+14 more)

### Community 45 - "run_lanes"
Cohesion: 0.16
Nodes (11): run_lanes(), run(), send(), upload_slot(), cli(), manager(), upload(), run() (+3 more)

### Community 46 - "Batch Manager Run Loop"
Cohesion: 0.12
Nodes (24): 3. 核心枢纽节点（God Nodes）, run_manager(), checkpoint(), dreamstime_log(), dreamstime_progress(), finish_asset(), _local_fallback_generate(), log() (+16 more)

### Community 47 - "Stock Stylized JSON Queue Production Rules (`KY-2000/google-img-generation`)"
Cohesion: 0.18
Nodes (10): 1. Hard Red Line #1 — STYLIZED NON-PHOTOREALISTIC ART ONLY (2D + Stylized 2.5D/3D Cartoon Allowed; Zero Real-World Photography), 2. Hard Red Line #2 — STRICT ZERO-TEXT & ANTI-PINK-ELEPHANT PROMPT HYGIENE, 3. Designer 4-Icon-Per-Image Queue Standard, 4. Curated Multi-Style Rotation Library (`references/style_catalog.json`), 5. Unified Skill-Managed Trends Keyword Packs (Zero Python Edits Required Locally), Allowed Stylized Visual Mediums, Mandatory Prompt Construction Rules, Stock Stylized JSON Queue Production Rules (`KY-2000/google-img-generation`) (+2 more)

### Community 48 - "GoogleTrendsCollector"
Cohesion: 0.15
Nodes (12): GoogleTrendsCollector, normalize_keywords(), FakeTrendsBackend, FetchGoogleTrendsCLITests, GoogleTrendsCollectorTests, format_presets(), format_summary(), load_keywords_file() (+4 more)

### Community 49 - "execute_manual_plan"
Cohesion: 0.16
Nodes (8): execute_manual_plan(), format_research_summary(), find_latest_trends_report(), PlannerRunResult, PlannerAndCliUsageIntegrationTests, fake_run(), fake_planner(), _sample_bg_items()

### Community 50 - "Adobe Rejected Dreamstime Playwright"
Cohesion: 0.20
Nodes (16): chunkFilesBySize(), fillRequired(), findField(), isEligible(), main(), modulePath, parseArgs(), parseSubmittedAt() (+8 more)

### Community 51 - "Stock Metadata Schema Validation"
Cohesion: 0.20
Nodes (3): validate_metadata(), MetadataTests, sample_metadata()

### Community 52 - "pathlib"
Cohesion: 0.09
Nodes (16): apply_local_memory_budgets(), _env_value(), is_local_oom_line(), local_memory_budgets(), preview_size(), run_local_image_test(), on_line(), progress() (+8 more)

### Community 53 - "StatsRecoveryTab"
Cohesion: 0.16
Nodes (4): _format_rate(), _provider_tag(), _provider_theme(), StatsRecoveryTab

### Community 55 - "GFlow Safety & Failure Tracking"
Cohesion: 0.19
Nodes (12): clear_failed_selection(), load_failed_selection(), load_gflow_fallback_pref(), load_gflow_profile_switch_pref(), load_gflow_profiles_pref(), load_gflow_safety_pref(), resolve_preview_preselection(), save_failed_selection() (+4 more)

### Community 56 - "main"
Cohesion: 0.06
Nodes (18): main(), parse_args(), main(), parse_args(), estimate_cost_usd(), extract_google_usage(), UsageLedger, _value() (+10 more)

### Community 57 - "manager_queues.py"
Cohesion: 0.09
Nodes (31): 核心红线 / Core Rules, 6. Mandatory Workflow & Verification Checklist, conversion_time_iso(), convert_candidates(), derive_run_id(), write_queue_atomic(), CandidateContractError, load_finder_candidates() (+23 more)

### Community 59 - ".test_add_from_idle_preview_starts_first_task_after_worker_exits"
Cohesion: 0.28
Nodes (4): QueuedTask, RunSettings, TaskDraft, descendants()

### Community 60 - "Queue Preview Filter Controls"
Cohesion: 0.26
Nodes (12): apply_filter(), click_status(), matches_status(), matching_files(), select_filtered(), select_lane(), show_details(), sort_by_date() (+4 more)

### Community 61 - "collect_statistics"
Cohesion: 0.16
Nodes (14): model_call_rows(), assets_with_sent_csv(), _classify_asset_bucket(), classify_recovery_assets(), collect_statistics(), format_time_window_label(), _has_valid_image_file(), _in_window() (+6 more)

### Community 62 - "Adobe Managed Upload & Draft Adapter"
Cohesion: 0.18
Nodes (7): paginatedAdapter(), CATEGORY_NAMES, createAdobeDraftAdapter(), durableJson(), managedDraftUpload(), readRecord(), recordNewAttempt()

### Community 63 - "parse_gflow_generation_output"
Cohesion: 0.25
Nodes (5): GFlowRunMeta, parse_gflow_generation_output(), _parse_gflow_json_payload(), supports_gflow_direct_http(), _valid_uuid()

### Community 65 - "Metadata Fallback & Dreamstime Recovery"
Cohesion: 0.12
Nodes (5): metadata(), metadata(), check_history(), send(), metadata()

### Community 67 - "preview_queues"
Cohesion: 0.13
Nodes (6): preview_queues(), local_sources(), preview_for_platforms(), preview_for_route(), preview_lane(), buttons()

### Community 68 - "GFlow Profile Project Resolution"
Cohesion: 0.14
Nodes (4): discover_gflow_profile_project(), _extract_project_id_from_json(), GFlowProfileState, write_gflow_profile_projects()

### Community 69 - "new_run_dir"
Cohesion: 0.12
Nodes (8): reviewed_selection(), simulate_asset_progress(), worker(), emit(), log(), simulation_log(), new_run_dir(), wait()

### Community 70 - ".generate"
Cohesion: 0.18
Nodes (3): GFlowMultiProfileRotationTests, fake_run(), native_output()

### Community 71 - "Local SD-CLI Memory Budget & Retry"
Cohesion: 0.16
Nodes (3): run_sd_cli(), LocalImageTestTests, generate()

### Community 72 - "Agy & Codex Planner Invocation"
Cohesion: 0.18
Nodes (7): inspect_cli_help(), invoke_agy_planner(), invoke_codex_planner(), PlannerCancelledError, PlannerError, _run_cancellable_command(), _should_use_brief_file()

### Community 74 - "._run"
Cohesion: 0.12
Nodes (9): FlowCapabilityUnavailable, FlowImageModelUnavailable, FlowModelQuotaReached, FlowPatchrightUnavailable, FlowThinkingControlUnavailable, FlowUploadConsentRequired, _invoke(), is_flow_model_quota_reached() (+1 more)

### Community 75 - "Any"
Cohesion: 0.15
Nodes (10): create_trends_backend(), _normalize_related_value(), _parse_interest_dataframe(), _parse_related_queries_mapping(), _parse_related_table(), _to_iso_date(), TrendsBackend, TrendspyBackend (+2 more)

### Community 76 - "Google API Usage Callback Tracking"
Cohesion: 0.26
Nodes (4): generate_image_bytes(), iter_inline_images(), ApiUsageCallbackTests, FinalImageSelectionTests

### Community 77 - "parse_gflow_profiles"
Cohesion: 0.25
Nodes (6): _worker(), _worker(), discover_gflow_profiles(), _extract_profile_names_from_json(), _parse_json_candidates(), _parse_text_auth_list()

### Community 78 - "_arg_value"
Cohesion: 0.13
Nodes (21): GFlowPacing, _arg_value(), DesktopGuiMultiProfileTests, fake_run(), fake_run(), fake_run(), pick_next(), GFlow0120ImprovementsTests (+13 more)

### Community 79 - "Windows Edge File Permission Helper"
Cohesion: 0.35
Nodes (10): Find-DescendantByNameRegex(), Find-DialogByNameRegex(), Find-ElementByNameRegex(), Get-Pattern(), Handle-AllowEditFilesPrompt(), Handle-FolderPicker(), Invoke-Element(), Set-ElementValue() (+2 more)

### Community 80 - "Node Package & Playwright Manifest"
Cohesion: 0.18
Nodes (10): devDependencies, playwright@^1.54.0, name, private, scripts, adobe-upload, adobe-upload:dry-run, xhs-download (+2 more)

### Community 81 - "Dreamstime Upload History Scraper"
Cohesion: 0.44
Nodes (9): loadPlaywright(), checkVerification(), main(), matches(), openHistory(), readPage(), readPager(), readRows() (+1 more)

### Community 82 - "read_gflow_profile_cooldowns"
Cohesion: 0.16
Nodes (8): detect_gflow_patchright(), discover_gflow_executable(), read_gflow_profile_cooldowns(), read_gflow_profile_projects(), _venv_has_patchright(), write_gflow_profile_cooldowns(), GFlowAntiWafTests, fake_run()

### Community 83 - "compact_trends_reports"
Cohesion: 0.25
Nodes (7): build_discover_highlights(), classify_rising_query(), is_rising_query_noise(), _numeric_rising_value(), compact_trends_reports(), _add_rising(), _add_top()

### Community 84 - "run_batch"
Cohesion: 0.17
Nodes (19): XhsBatchCsvTests, XhsBatchDiscoveryTests, XhsBatchWorkflowTests, BatchConfig, BatchResult, build_adobe_upload_command(), FolderResult, list_valid_xhs_folders() (+11 more)

### Community 85 - "3. 核心枢纽节点（God Nodes）"
Cohesion: 0.20
Nodes (10): 1. 扫描概览与指标, 2. 系统架构拓扑, 4. 生成的知识图谱产物（`graphify-out/`）, 5. 常用查询与维护命令, 6. Git 提交自动触发机制, Graphify 知识图谱与仓库架构总览 (`google-img-generation`), 手动更新与导出, 排查与控制命令 (+2 more)

### Community 86 - "stock-2d-json-rules"
Cohesion: 0.29
Nodes (6): 1) 队列门禁 + 0-Token 全库主题/单 Icon 双层查重, 2) 校验风格配方目录自身合规性, 3) 本地一键调用 Skill 词包跑 Google Trends, stock-2d-json-rules, 快速用法 / Quick Usage, 目录结构 / Repository Layout

### Community 87 - "metadata_validator.py"
Cohesion: 0.38
Nodes (4): enrich_metadata(), MetadataValidationError, normalize_keyword(), parse_categories()

### Community 88 - "parse_args"
Cohesion: 0.14
Nodes (8): get_default_image_model(), get_default_metadata_model(), main(), parse_args(), resolve_image_model_alias(), resolve_metadata_model_alias(), ArgParsingTests, ModelAliasTests

### Community 89 - "QueueIdAllocationTests"
Cohesion: 0.42
Nodes (3): background(), queue(), QueueIdAllocationTests

### Community 90 - "candidate"
Cohesion: 0.25
Nodes (3): candidate(), CandidateContractTests, CandidateConversionTests

### Community 93 - "save_metadata_outputs"
Cohesion: 0.32
Nodes (4): parse_metadata_response(), save_metadata_outputs(), MetadataOutputTests, MetadataParsingTests

### Community 96 - "plan_stock_queue.py"
Cohesion: 0.26
Nodes (6): format_cli_models_report(), parse_trends_keywords(), run_manual_trends_research(), _sample_trends_report(), main(), parse_args()

### Community 97 - "OutputLayoutTests"
Cohesion: 0.22
Nodes (3): save_prompt(), save_run_config(), OutputLayoutTests

### Community 98 - "Daily Stock Pipeline PowerShell Runner"
Cohesion: 0.38
Nodes (3): Invoke-LoggedProcess(), Read-LaneCliUsage(), Write-Log()

### Community 110 - ".test_research_modes_fresh_vs_remix_validation_and_runner"
Cohesion: 0.18
Nodes (7): _completed(), fake_run(), fake_run(), fake_subproc(), fake_lanes(), fake_preview(), fake_subproc()

### Community 114 - "_assemble_and_validate_image_queue"
Cohesion: 0.20
Nodes (9): _assemble_and_validate_image_queue(), build_icon_set_prompt(), find_icon_conflict(), find_theme_conflict(), normalize_icon_tokens(), normalize_theme_tokens(), recommend_icon_grid(), _stem_token() (+1 more)

## Ambiguous Edges - Review These
- `Legacy Vertex AI API Key Env Var (GOOGLE_API_KEY)` → `Vertex AI Authentication & Multi-Provider Metadata Policy`  [AMBIGUOUS]
  READMD_zh.md · relation: conceptually_related_to

## Knowledge Gaps
- **9 isolated node(s):** `H-Drive Output Directory Junction Migration`, `Versioned Schemas & Strict Prompt/Metadata Validators`, `Adobe Performance Snapshot Importer`, `Dual Human-Readable & JSON Session Telemetry`, `NVIDIA NIM Metadata Provider Implementation Plan` (+4 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 539 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **27 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Registry` connect `Registry` to `batch_manager.py`, `sample_queue`, `stock_batch_manager.py`, `ManagerTests`, `sample_model_metadata`, `managed_dreamstime.py`, `Pipeline Orchestrator & Lanes`, `run_recovery`, `Adobe Rejections to Dreamstime`, `manager_video.py`, `ManagerTests`, `run_lanes`, `Batch Manager Run Loop`, `pathlib`, `main`, `manager_queues.py`, `collect_statistics`, `preview_queues`, `QueueIdAllocationTests`, `.test_gflow_resumes_after_upscale_failure_and_cooldown`?**
  _High betweenness centrality (0.044) - this node is a cross-community bridge._
- **Are the 24 inferred relationships involving `Registry` (e.g. with `3. 核心枢纽节点（God Nodes）` and `mark_batch_uploaded_draft()`) actually correct?**
  _`Registry` has 24 INFERRED edges - model-reasoned connections that need verification._
- **What connects `H-Drive Output Directory Junction Migration`, `Versioned Schemas & Strict Prompt/Metadata Validators`, `Adobe Performance Snapshot Importer` to the rest of the system?**
  _9 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `cli_usage.py` be split into smaller, more focused modules?**
  _Cohesion score 0.06092384519350812 - nodes in this community are weakly interconnected._
- **Why does `3. 核心枢纽节点（God Nodes）` connect `Batch Manager Run Loop` to `Video Queue & GFlow Auth`, `Queue Planner & Trends Helpers`, `Pipeline Orchestrator & Lanes`, `Registry`, `Desktop GUI Task & Log Controls`, `Planner Tab File Browsers`, `run_recovery`, `CronJob`, `GFlow Multi-Profile Image Routing`, `ManagerTests`, `_arg_value`, `3. 核心枢纽节点（God Nodes）`?**
  _High betweenness centrality (0.036) - this node is a cross-community bridge._
- **Are the 5 inferred relationships involving `ManagerTests` (e.g. with `3. 核心枢纽节点（God Nodes）` and `GFlowDeferred`) actually correct?**
  _`ManagerTests` has 5 INFERRED edges - model-reasoned connections that need verification._

### Low-confidence Hints
_AMBIGUOUS edges — the extractor was unsure. Verify before acting on these._

- **What is the exact relationship between `Legacy Vertex AI API Key Env Var (GOOGLE_API_KEY)` and `Vertex AI Authentication & Multi-Provider Metadata Policy`?**
  _Edge tagged AMBIGUOUS (relation: conceptually_related_to) - confidence is low._