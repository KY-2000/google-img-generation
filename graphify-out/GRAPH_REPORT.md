# Graph Report - google-img-generation  (2026-12-22)

## Corpus Check
- 143 files · ~228,689 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: (none) 3, .csv 1, .ico 1)

## Summary
- 2829 nodes · 9109 edges · 126 communities (99 shown, 27 thin omitted)
- Extraction: 91% EXTRACTED · 9% INFERRED · 0% AMBIGUOUS · INFERRED: 775 edges (avg confidence: 0.87)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `c356cb20`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- cli_usage.py
- test_stock_pipeline.py
- Video Queue & GFlow Auth
- .get_asset
- cli_metadata.py
- test_skill_rules.py
- remove_background_ffmpeg
- Queue Planner & Trends Helpers
- GFlow Video Generation
- stock_batch_manager.py
- batch_manager.py
- xhs_wallpaper_workflow.py
- Stock Icon Pipeline V1 Architecture Guide
- CLI Model Discovery & Prefs
- ManagerTests
- XHS Playwright Downloader
- sample_model_metadata
- managed_dreamstime.py
- .process_asset
- Registry
- Registry
- Desktop GUI Task & Log Controls
- video_qc.py
- Planner Tab File Browsers
- main.py
- run_recovery
- Prompt Templates & Dreamstime Taxonomy
- Creative Style & Motion Catalogs
- .collect
- audit_2d_queue.py
- Adobe Rejections to Dreamstime
- Windows Task Scheduler Backend
- cron_scheduler.py
- Planner & CLI Usage Integration Tests
- Repository Rules & Project READMEs
- GFlow Multi-Profile Image Routing
- Desktop Cron Scheduler Tab UI
- managed_adobe.py
- Metadata Chain Dialog UI
- Google Trends RSS Annotation
- Main Retry & Timestamp Utilities
- OS Scheduler Backend Interface
- batch_manager.py
- Adobe Stock Playwright Uploader
- run_lanes
- run_manager
- Stock Stylized JSON Queue Production Rules (`KY-2000/google-img-generation`)
- GoogleTrendsCollector
- parse_args
- Adobe Rejected Dreamstime Playwright
- Stock Metadata Schema Validation
- run_local_image_test
- .test_dreamstime_saved_script_assets_are_selectable_without_generation
- .start_planning
- GFlow Safety & Failure Tracking
- BigQueryBillingReconciler
- json
- Desktop Manager Queue Handoff
- .test_add_from_idle_preview_starts_first_task_after_worker_exits
- Queue Preview Filter Controls
- collect_statistics
- Adobe Managed Upload & Draft Adapter
- git_sync
- Metadata Fallback & Dreamstime Recovery
- Desktop Progress Panel Widget
- manager_lanes.py
- ._generate_with_profile
- new_run_dir
- GFlowPacing
- Local SD-CLI Memory Budget & Retry
- sample_model_metadata
- Generated Image Gallery Widget
- ._run
- Any
- Google API Usage Callback Tracking
- .append
- _arg_value
- Windows Edge File Permission Helper
- Node Package & Playwright Manifest
- Dreamstime Upload History Scraper
- read_gflow_profile_cooldowns
- compact_trends_reports
- run_batch
- 3. 核心枢纽节点（God Nodes）
- stock-2d-json-rules
- SQLite Registry, Pillow QC & Staging Modules Plan
- parse_args
- QueueClaims
- convert_candidates
- Windows Forms Manager Launcher
- test_gflow_profiles.py
- save_metadata_outputs
- Cron Scheduler GUI CRUD Tests
- Adobe Stock Batch Manager Guide
- google_trends.py
- simulate_upload_progress
- Daily Stock Pipeline PowerShell Runner
- LocalStockPipeline
- LinuxCrontabBackend
- .set
- .test_gflow_resumes_after_upscale_failure_and_cooldown
- .test_example_queue_passes_dry_run_and_end_to_end_pipeline
- .validate
- load_metadata_chain_config
- .test_image_429_stops_queued_assets_and_resume_reuses_active_success
- _StubDataFrame
- READMD_zh.md Legacy Chinese CLI Guide
- XhsWorkflowTests
- manager_gallery.py
- .__init__
- FilenameAndCsvTests
- build_upload_command
- .test_codex_cli_metadata_downscales_image_passes_flags_records_usage_and_cleans_up
- MetadataChainFallbackPipelineTests
- Standalone Missing-Rembg Backfill Script
- asset_ranges.py
- _RejectionMetadata

## God Nodes (most connected - your core abstractions)
1. `Registry` - 162 edges
2. `ManagerTests` - 107 edges
3. `Desktop` - 92 edges
4. `StockPipeline` - 85 edges
5. `run_manager()` - 83 edges
6. `run_recovery()` - 82 edges
7. `GFlowImages` - 73 edges
8. `PlannerTab` - 72 edges
9. `plan_stock_queue()` - 70 edges
10. `sample_model_metadata()` - 55 edges

## Surprising Connections (you probably didn't know these)
- `3. Designer 4-Icon-Per-Image Queue Standard` --references--> `prepare_queue_asset_ids()`  [INFERRED]
  .agents/skills/stock-2d-json-rules/SKILL.md → stock_pipeline/queue_ids.py
- `3. 核心枢纽节点（God Nodes）` --references--> `Desktop`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_batch_manager.py
- `3. 核心枢纽节点（God Nodes）` --references--> `run_manager()`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/batch_manager.py
- `3. 核心枢纽节点（God Nodes）` --references--> `CronJob`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/cron_scheduler.py
- `3. 核心枢纽节点（God Nodes）` --references--> `GFlowPacing`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/gflow_image.py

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

## Communities (126 total, 27 thin omitted)

### Community 0 - "cli_usage.py"
Cohesion: 0.06
Nodes (46): _accumulate_bucket(), _aggregate_records_by_window(), _new_group(), append_project_ledger(), _as_float(), _as_int(), build_usage_summary(), CliUsageTracker (+38 more)

### Community 1 - "test_stock_pipeline.py"
Cohesion: 0.14
Nodes (7): generate_original_image(), inspect_image(), enrich_metadata(), MetadataValidationError, parse_categories(), render_image_prompt_file(), ImageQcTests

### Community 2 - "Video Queue & GFlow Auth"
Cohesion: 0.07
Nodes (13): check_gflow_auth(), _discover_gflow_executable(), execute_video_draft_upload_only(), inspect_video_queue_state(), list_video_queue_files(), _resolve_media_path(), VideoManagerTab, _worker() (+5 more)

### Community 3 - ".get_asset"
Cohesion: 0.12
Nodes (6): CliLanesAndRecoveryWiringTests, fake_pipeline(), ContractTests, RegistryTests, sample_asset(), sample_queue()

### Community 4 - "cli_metadata.py"
Cohesion: 0.14
Nodes (11): CliMetadataError, _extract_metadata_json_string(), generate_agy_cli_metadata_text(), generate_codex_cli_metadata_text(), _looks_unavailable_error(), _prepare_cli_vision_image(), _record_cli_metadata_usage(), _workspace_relative_or_abs() (+3 more)

### Community 5 - "test_skill_rules.py"
Cohesion: 0.14
Nodes (14): audit_prompt_with_skill(), audit_queue_file_with_skill(), load_skill_audit_module(), load_skill_style_catalog(), load_skill_trends_keywords(), load_skill_visual_style_entries(), resolve_skill_style_catalog_path(), resolve_skill_trends_keywords_file() (+6 more)

### Community 6 - "remove_background_ffmpeg"
Cohesion: 0.12
Nodes (12): build_ffmpeg_command(), create_temp_png_path(), decontaminate_edge_spill(), detect_background_rgb_from_edges(), extract_edge_pixels(), find_missing_background_removals(), remove_background_ffmpeg(), rgb_to_ffmpeg_hex() (+4 more)

### Community 7 - "Queue Planner & Trends Helpers"
Cohesion: 0.06
Nodes (56): should_relax_cartoon_animal_avoid(), AgyQuotaError, _apply_planner_filename_prefix(), _assemble_and_validate_image_queue(), _assemble_and_validate_video_queue(), build_icon_set_prompt(), _build_inline_prompt(), build_planner_output_schema() (+48 more)

### Community 8 - "GFlow Video Generation"
Cohesion: 0.12
Nodes (7): FlowActivityRejected, GFlowDeferred, _extract_media_id(), _find_exported_video(), GFlowVideos, validate_video_generation_request(), GFlowVideoRunnerTests

### Community 9 - "stock_batch_manager.py"
Cohesion: 0.10
Nodes (17): push(), connect(), log(), format_platform_progress(), reviewed_selection(), simulate_asset_progress(), configured_local_image_models(), cdp_connected() (+9 more)

### Community 10 - "batch_manager.py"
Cohesion: 0.17
Nodes (14): expand_metadata_chain_routes(), parse_metadata_chain_spec(), GFlowVideoPacing, execute_video_queue_run(), _build_metadata_client(), generate_validated_video_metadata(), load_video_queue(), main() (+6 more)

### Community 11 - "xhs_wallpaper_workflow.py"
Cohesion: 0.10
Nodes (28): save_text_output(), XhsConfigTests, XhsInputTests, XhsPromptTests, parse_args(), build_chat_prompt_payload(), build_wallpaper_reverse_user_prompt(), generate_chat_prompt_text() (+20 more)

### Community 12 - "Stock Icon Pipeline V1 Architecture Guide"
Cohesion: 0.20
Nodes (8): Commercial Backgrounds Pipeline Guide, Commercial Background Queue Contract (Route A), Stock Icon Pipeline V1 Architecture Guide, Finder Candidate Lineage & Conversion Workflow, Adobe Performance Snapshot Importer, Finder Candidate Conversion Layer Implementation Plan, Adobe Rejected to Dreamstime Automation Plan, Rejection Date Cutoff, Local Lookup & Category Scoring

### Community 13 - "CLI Model Discovery & Prefs"
Cohesion: 0.11
Nodes (26): _dedupe_models(), default_planner_cli_prefs(), _default_tool_state(), format_cli_models_report(), get_cli_model_choices(), _load_agy_plugin_catalog_fallback(), load_cli_models_state(), normalize_cli_effort() (+18 more)

### Community 15 - "XHS Playwright Downloader"
Cohesion: 0.12
Nodes (41): actionCooldown(), assertNoPlatformWarning(), changedValidFolders(), chooseAllLoadedNotes(), clickByText(), clickFirstVisible(), clickLikelyDownloaderFloatingButton(), clickOptionLike() (+33 more)

### Community 16 - "sample_model_metadata"
Cohesion: 0.11
Nodes (22): _png_bytes(), StatisticsAndRecoveryTests, fake_pipeline(), fake_gen(), fake_meta(), fake_pipeline(), fake_uploader(), fake_pipeline() (+14 more)

### Community 17 - "managed_dreamstime.py"
Cohesion: 0.14
Nodes (24): assets_with_sent_csv(), _check_history(), _invalid_image_format(), _read_history_with_verification(), _read_state(), _save_state(), _send_jpegs(), _state_path() (+16 more)

### Community 18 - ".process_asset"
Cohesion: 0.10
Nodes (10): main(), mark_batch_uploaded_draft(), validate_batch_ready_for_upload(), FlowSubmitUncertain, AssetLogger, begin_image(), request_metadata(), InvalidTransition (+2 more)

### Community 19 - "Registry"
Cohesion: 0.10
Nodes (6): StockPipeline, CommercialBackgroundTests, generate(), PipelineIsolationTests, generate_image(), generate_metadata()

### Community 20 - "Registry"
Cohesion: 0.12
Nodes (9): import_performance_csv(), asset_config(), Registry, verify_asset_identity(), CandidateRegistryTests, PerformanceImportTests, sample_queue(), StagingTests (+1 more)

### Community 21 - "Desktop GUI Task & Log Controls"
Cohesion: 0.11
Nodes (5): Desktop, _on_saved(), _on_scanned(), parse_gflow_profiles(), open_desktop_target()

### Community 22 - "video_qc.py"
Cohesion: 0.19
Nodes (11): extract_contact_sheet(), _extract_probe_metrics(), _find_binary(), inspect_video(), is_allowed_fps(), nearest_allowed_fps(), parse_frame_rate(), prepare_adobe_video() (+3 more)

### Community 24 - "main.py"
Cohesion: 0.09
Nodes (40): build_metadata_client(), main(), parse_args(), build_client(), build_gemini_developer_client(), build_global_vertex_client(), build_google_client(), build_metadata_user_prompt() (+32 more)

### Community 25 - "run_recovery"
Cohesion: 0.10
Nodes (26): has_generated_image(), local_command(), short_keyword_message(), LocalStockPipeline, run_recovery(), completed_count(), dreamstime_log(), dreamstime_progress() (+18 more)

### Community 26 - "Prompt Templates & Dreamstime Taxonomy"
Cohesion: 0.08
Nodes (19): Dreamstime Holidays Categories, Dreamstime Illustrations & Clipart Categories, Dreamstime Category Taxonomy, Dreamstime Web Design Graphics Categories, Icon Set Image Prompt Template v1, Image Metadata & Boolean QC JSON Schema, Adobe Stock Image Metadata Prompt v2, Commercial Background Queue Item Schema (+11 more)

### Community 27 - "Creative Style & Motion Catalogs"
Cohesion: 0.10
Nodes (22): build_creative_guidance(), format_catalog_listing(), format_preset_label(), get_camera_motion_choices(), get_subject_motion_choices(), get_visual_style_choices(), load_camera_motions_catalog(), load_visual_styles_catalog() (+14 more)

### Community 28 - ".collect"
Cohesion: 0.17
Nodes (4): GoogleTrendsCollector, is_closed_historical_timeframe(), is_rate_limit_error(), GoogleTrendsCollectorTests

### Community 29 - "audit_2d_queue.py"
Cohesion: 0.29
Nodes (9): audit_dedup_against_repo(), audit_prompt_pair(), audit_queue_file(), audit_style_catalog(), extract_asset_icons(), jaccard(), main(), normalize_fingerprint() (+1 more)

### Community 30 - "Adobe Rejections to Dreamstime"
Cohesion: 0.14
Nodes (13): AdobeRejection, build_dreamstime_row(), LocalAsset, parse_adobe_rejections(), prepare_manifest(), resolve_local_asset(), stage_manifest_images(), DreamstimeRejectionTests (+5 more)

### Community 31 - "Windows Task Scheduler Backend"
Cohesion: 0.25
Nodes (8): build_windows_list_script(), build_windows_register_script(), build_windows_unregister_script(), _ps_encoded_command(), _ps_single_quote(), windows_task_name(), WindowsTaskSchedulerBackend, fake_run()

### Community 32 - "cron_scheduler.py"
Cohesion: 0.11
Nodes (22): _default_subprocess_run(), resolve_generation_dispatch(), resolve_target_platforms(), run_cron_job(), log(), compute_next_run(), _default_run_cmd(), delete_cron_job() (+14 more)

### Community 33 - "Planner & CLI Usage Integration Tests"
Cohesion: 0.08
Nodes (15): PlannerAndCliUsageIntegrationTests, fake_run(), fake_run(), _copy_repo_contracts(), ManualPlannerAndGuiHandoffTests, fake_run(), fake_run(), _mk() (+7 more)

### Community 34 - "Repository Rules & Project READMEs"
Cohesion: 0.21
Nodes (11): Designer 4-Icon-Per-Image Queue Standard (Route A), AGENTS.md Repository Production Rules, Adobe Rejected Assets to Dreamstime Workflow, Adobe Stock Batch Manager (Windows), Dreamstime FTP Metadata CSV Workflow (prepare_dreamstime_csv.py), Stock Icon Pipeline V1 (run_stock_pipeline.py), macOS Google Flow (gflow) Production & Draft Upload Workflow, GenAI SDK & Flow CLI Dependencies (google-genai, gflow-cli) (+3 more)

### Community 35 - "GFlow Multi-Profile Image Routing"
Cohesion: 0.15
Nodes (4): _compact_error(), GFlowImages, _build_t2i_args(), _exec_t2i()

### Community 36 - "Desktop Cron Scheduler Tab UI"
Cohesion: 0.13
Nodes (3): new_job_id(), CronSchedulerTab, _reverse_map()

### Community 37 - "managed_adobe.py"
Cohesion: 0.26
Nodes (7): build_adobe_csv(), read_adobe_csv(), validate_csv_images(), validate_csv_videos(), build_combined_batch(), file_hash(), managed_upload_command()

### Community 38 - "Metadata Chain Dialog UI"
Cohesion: 0.13
Nodes (16): open_metadata_chain_dialog(), _apply_preset(), _move(), _on_tree_click(), _populate_cli_model_pickers(), _refresh(), _run_model_scan(), _worker() (+8 more)

### Community 40 - "Google Trends RSS Annotation"
Cohesion: 0.14
Nodes (8): annotate_rss_items(), _child_text(), classify_rss_item(), _local_tag(), parse_approx_traffic(), parse_trends_rss_xml(), summarize_series(), GoogleTrendsHelpersTests

### Community 41 - "Main Retry & Timestamp Utilities"
Cohesion: 0.21
Nodes (8): is_retryable_error(), iso_timestamp(), round_duration(), run(), run_step_with_retries(), run_step_with_timing(), RunLogger, RunFlowTests

### Community 42 - "OS Scheduler Backend Interface"
Cohesion: 0.19
Nodes (6): BaseOSchedulerBackend, build_macos_plist_dict(), get_os_scheduler_backend(), macos_agent_label(), MacOSLaunchdBackend, resolve_python_executable()

### Community 43 - "batch_manager.py"
Cohesion: 0.09
Nodes (14): main(), saved_asset_ready(), upload_process(), validate_test_queue(), write_report(), describe_gflow_route_hint(), reconcile_receipts(), snapshot_baseline() (+6 more)

### Community 44 - "Adobe Stock Playwright Uploader"
Cohesion: 0.16
Nodes (22): playwright, clickFirstVisible(), ensureCheckbox(), imageUploadTransport(), loadPlaywright(), main(), makeLogger(), nextRunDir() (+14 more)

### Community 45 - "run_lanes"
Cohesion: 0.13
Nodes (12): model_call_rows(), run_lanes(), run(), send(), upload_slot(), cli(), manager(), upload() (+4 more)

### Community 46 - "run_manager"
Cohesion: 0.05
Nodes (34): local_fallback_generate(), estimate_cost_usd(), extract_google_usage(), UsageLedger, _value(), run_manager(), checkpoint(), dreamstime_log() (+26 more)

### Community 47 - "Stock Stylized JSON Queue Production Rules (`KY-2000/google-img-generation`)"
Cohesion: 0.18
Nodes (10): 1. Hard Red Line #1 — STYLIZED NON-PHOTOREALISTIC ART ONLY (2D + Stylized 2.5D/3D Cartoon Allowed; Zero Real-World Photography), 2. Hard Red Line #2 — STRICT ZERO-TEXT & ANTI-PINK-ELEPHANT PROMPT HYGIENE, 3. Designer 4-Icon-Per-Image Queue Standard, 4. Curated Multi-Style Rotation Library (`references/style_catalog.json`), 5. Unified Skill-Managed Trends Keyword Packs (Zero Python Edits Required Locally), Allowed Stylized Visual Mediums, Mandatory Prompt Construction Rules, Stock Stylized JSON Queue Production Rules (`KY-2000/google-img-generation`) (+2 more)

### Community 48 - "GoogleTrendsCollector"
Cohesion: 0.14
Nodes (10): FakeRateLimitError, FakeTrendsBackend, FetchGoogleTrendsCLITests, format_presets(), format_summary(), load_keywords_file(), main(), parse_args() (+2 more)

### Community 49 - "parse_args"
Cohesion: 0.19
Nodes (3): parse_args(), ImageCliGflowUpgradeTests, CommandUsageIntegrationTests

### Community 50 - "Adobe Rejected Dreamstime Playwright"
Cohesion: 0.20
Nodes (16): chunkFilesBySize(), fillRequired(), findField(), isEligible(), main(), modulePath, parseArgs(), parseSubmittedAt() (+8 more)

### Community 51 - "Stock Metadata Schema Validation"
Cohesion: 0.17
Nodes (4): normalize_keyword(), validate_metadata(), MetadataTests, sample_metadata()

### Community 52 - "run_local_image_test"
Cohesion: 0.27
Nodes (7): apply_local_memory_budgets(), _env_value(), is_local_oom_line(), local_memory_budgets(), run_local_image_test(), on_line(), progress()

### Community 53 - ".test_dreamstime_saved_script_assets_are_selectable_without_generation"
Cohesion: 0.16
Nodes (4): _format_rate(), _provider_tag(), _provider_theme(), StatsRecoveryTab

### Community 55 - "GFlow Safety & Failure Tracking"
Cohesion: 0.20
Nodes (10): clear_failed_selection(), load_gflow_profile_switch_pref(), load_gflow_profiles_pref(), load_gflow_safety_pref(), save_failed_selection(), save_gflow_fallback_pref(), save_gflow_profile_switch_pref(), save_gflow_profiles_pref() (+2 more)

### Community 56 - "BigQueryBillingReconciler"
Cohesion: 0.17
Nodes (8): main(), parse_args(), BigQueryBillingReconciler, reconcile_summary_file(), reconcile_usage_directory(), resolve_bq_command(), BigQueryBillingReconcilerTests, runner()

### Community 57 - "json"
Cohesion: 0.07
Nodes (29): 核心红线 / Core Rules, 6. Mandatory Workflow & Verification Checklist, conversion_time_iso(), convert_candidates(), derive_run_id(), write_queue_atomic(), CandidateContractError, load_finder_candidates() (+21 more)

### Community 58 - "Desktop Manager Queue Handoff"
Cohesion: 0.22
Nodes (3): load_gflow_fallback_pref(), RunSettings, fake_thread()

### Community 60 - "Queue Preview Filter Controls"
Cohesion: 0.24
Nodes (13): apply_filter(), click_status(), matches_status(), matching_files(), select_filtered(), select_lane(), show_details(), sort_by_date() (+5 more)

### Community 61 - "collect_statistics"
Cohesion: 0.14
Nodes (16): QueueState, _asset_source_meta(), _classify_asset_bucket(), classify_recovery_assets(), collect_statistics(), format_time_window_label(), _has_valid_image_file(), _in_window() (+8 more)

### Community 62 - "Adobe Managed Upload & Draft Adapter"
Cohesion: 0.18
Nodes (7): paginatedAdapter(), CATEGORY_NAMES, createAdobeDraftAdapter(), durableJson(), managedDraftUpload(), readRecord(), recordNewAttempt()

### Community 63 - "git_sync"
Cohesion: 0.20
Nodes (6): git_sync(), git(), _manager_git(), _name_status(), push_to_main(), GitAndPrivacyTests

### Community 67 - "manager_lanes.py"
Cohesion: 0.14
Nodes (9): preview_queues(), local_sources(), preview_for_platforms(), preview_for_route(), preview_lane(), _adobe_uploaded_indexes(), adopt_existing_finder_run(), dreamstime_sources() (+1 more)

### Community 68 - "._generate_with_profile"
Cohesion: 0.09
Nodes (10): discover_gflow_profile_project(), _extract_project_id_from_json(), GFlowProfileState, GFlowRunMeta, parse_gflow_generation_output(), _parse_gflow_json_payload(), resolve_gflow_model_name(), supports_gflow_direct_http() (+2 more)

### Community 69 - "new_run_dir"
Cohesion: 0.11
Nodes (8): QueuedTask, TaskDraft, worker(), emit(), log(), simulation_log(), new_run_dir(), wait()

### Community 70 - "GFlowPacing"
Cohesion: 0.18
Nodes (7): _load_saved_gflow_prefs(), GFlowPacing, read_gflow_profile_cooldowns(), DesktopGuiMultiProfileTests, GFlow0120ImprovementsTests, GFlowMultiProfileRotationTests, fake_run()

### Community 71 - "Local SD-CLI Memory Budget & Retry"
Cohesion: 0.28
Nodes (3): run_sd_cli(), LocalImageTestTests, generate()

### Community 72 - "sample_model_metadata"
Cohesion: 0.20
Nodes (10): metadata(), metadata(), metadata(), metadata(), metadata(), fake_meta(), generate_metadata(), generate_metadata() (+2 more)

### Community 74 - "._run"
Cohesion: 0.12
Nodes (9): FlowCapabilityUnavailable, FlowImageModelUnavailable, FlowModelQuotaReached, FlowPatchrightUnavailable, FlowThinkingControlUnavailable, FlowUploadConsentRequired, _invoke(), is_flow_model_quota_reached() (+1 more)

### Community 75 - "Any"
Cohesion: 0.19
Nodes (8): _normalize_related_value(), _parse_interest_dataframe(), _parse_related_queries_mapping(), _parse_related_table(), _to_iso_date(), TrendspyBackend, TrendspygBackend, BackendAdaptersTests

### Community 76 - "Google API Usage Callback Tracking"
Cohesion: 0.26
Nodes (4): generate_image_bytes(), iter_inline_images(), ApiUsageCallbackTests, FinalImageSelectionTests

### Community 77 - ".append"
Cohesion: 0.25
Nodes (6): _worker(), _worker(), discover_gflow_profiles(), _extract_profile_names_from_json(), _parse_json_candidates(), _parse_text_auth_list()

### Community 78 - "_arg_value"
Cohesion: 0.19
Nodes (17): _arg_value(), fake_run(), fake_run(), fake_run(), pick_next(), fake_run(), fake_run(), fake_run() (+9 more)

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
Cohesion: 0.18
Nodes (6): detect_gflow_patchright(), discover_gflow_executable(), read_gflow_profile_projects(), _venv_has_patchright(), write_gflow_profile_cooldowns(), GFlowAntiWafTests

### Community 83 - "compact_trends_reports"
Cohesion: 0.25
Nodes (7): build_discover_highlights(), classify_rising_query(), is_rising_query_noise(), _numeric_rising_value(), compact_trends_reports(), _add_rising(), _add_top()

### Community 84 - "run_batch"
Cohesion: 0.16
Nodes (19): XhsBatchCsvTests, XhsBatchDiscoveryTests, XhsBatchWorkflowTests, BatchConfig, BatchResult, build_adobe_upload_command(), FolderResult, list_valid_xhs_folders() (+11 more)

### Community 85 - "3. 核心枢纽节点（God Nodes）"
Cohesion: 0.18
Nodes (11): 1. 扫描概览与指标, 2. 系统架构拓扑, 3. 核心枢纽节点（God Nodes）, 4. 生成的知识图谱产物（`graphify-out/`）, 5. 常用查询与维护命令, 6. Git 提交自动触发机制, Graphify 知识图谱与仓库架构总览 (`google-img-generation`), 手动更新与导出 (+3 more)

### Community 86 - "stock-2d-json-rules"
Cohesion: 0.29
Nodes (6): 1) 队列门禁 + 0-Token 全库主题/单 Icon 双层查重, 2) 校验风格配方目录自身合规性, 3) 本地一键调用 Skill 词包跑 Google Trends, stock-2d-json-rules, 快速用法 / Quick Usage, 目录结构 / Repository Layout

### Community 87 - "SQLite Registry, Pillow QC & Staging Modules Plan"
Cohesion: 0.16
Nodes (8): Stock Icon Pipeline V1 Implementation Plan, Versioned Schemas & Strict Prompt/Metadata Validators, SQLite Registry, Pillow QC & Staging Modules Plan, NVIDIA NIM Metadata Provider Implementation Plan, Session Logging and Retries Implementation Plan, Dual Human-Readable & JSON Session Telemetry, XHS Wallpaper Agent Automation Plan, Deterministic Folder-In / Folder-Out XHS Workflow

### Community 88 - "parse_args"
Cohesion: 0.17
Nodes (6): main(), parse_args(), resolve_image_model_alias(), resolve_metadata_model_alias(), ArgParsingTests, ModelAliasTests

### Community 89 - "QueueClaims"
Cohesion: 0.13
Nodes (11): QueueSource, unnumbered_variant(), queue_key(), QueueClaims, ClaimsTests, compete(), DeviceTests, git() (+3 more)

### Community 90 - "convert_candidates"
Cohesion: 0.25
Nodes (3): candidate(), CandidateContractTests, CandidateConversionTests

### Community 92 - "test_gflow_profiles.py"
Cohesion: 0.15
Nodes (7): is_flow_403_or_activity_rejection(), fake_pipeline(), native_output(), GFlowProfileParsingAndDetectionTests, _make_2k_png_bytes(), OrchestratorMultiProfileFallbackTests, fake_local_generate()

### Community 93 - "save_metadata_outputs"
Cohesion: 0.32
Nodes (4): parse_metadata_response(), save_metadata_outputs(), MetadataOutputTests, MetadataParsingTests

### Community 94 - "Cron Scheduler GUI CRUD Tests"
Cohesion: 0.20
Nodes (3): CronJob, CronSchedulerTabGuiTests, FakeOSBackend

### Community 95 - "Adobe Stock Batch Manager Guide"
Cohesion: 0.27
Nodes (7): Adobe Stock Batch Manager Guide, Batch Manager Adobe Rejects to Dreamstime Workflow, Dreamstime FTP & Uploads History Verification, Cloud, Local MiniMax H3 & Dual-Route Production, Sequential Multi-Platform Run Queue & Offline Test Mode, Cross-Platform Scheduled Cron Jobs, H-Drive Output Directory Junction Migration

### Community 96 - "google_trends.py"
Cohesion: 0.11
Nodes (14): batch_keywords(), normalize_keywords(), now_kl(), now_kl_iso(), now_kl_stamp(), write_json_atomic(), save_video_queue_media_updates(), parse_trends_keywords() (+6 more)

### Community 97 - "simulate_upload_progress"
Cohesion: 0.20
Nodes (7): simulate_upload_progress(), log_stage(), simulated_history_progress(), simulated_reader(), DreamstimeJpegRejected, DreamstimeTitleRejected, DreamstimeVerificationRequired

### Community 98 - "Daily Stock Pipeline PowerShell Runner"
Cohesion: 0.38
Nodes (3): Invoke-LoggedProcess(), Read-LaneCliUsage(), Write-Log()

### Community 101 - "LinuxCrontabBackend"
Cohesion: 0.30
Nodes (3): build_linux_cron_lines(), LinuxCrontabBackend, merge_linux_crontab()

### Community 109 - ".test_example_queue_passes_dry_run_and_end_to_end_pipeline"
Cohesion: 0.18
Nodes (7): GFlowVideoResult, GenerateStockVideosCLITests, fake_inspect(), fake_meta(), generate(), generate(), generate()

### Community 110 - ".validate"
Cohesion: 0.15
Nodes (10): normalize_weekdays(), parse_times(), _completed(), CronSchedulerUnitTests, fake_run(), fake_run(), fake_subproc(), fake_lanes() (+2 more)

### Community 111 - "load_metadata_chain_config"
Cohesion: 0.36
Nodes (7): active_metadata_chain_ids(), default_metadata_chain_config(), format_auto_chain_dropdown_label(), format_metadata_chain_short(), load_metadata_chain_config(), normalize_metadata_chain_config(), save_metadata_chain_config()

### Community 114 - "READMD_zh.md Legacy Chinese CLI Guide"
Cohesion: 0.38
Nodes (7): Adobe Stock 21-Category Numeric Taxonomy (category-code.txt), Adobe Stock Bulk Metadata CSV Specification (csv-format.txt), READMD_zh.md Legacy Chinese CLI Guide, Legacy Vertex AI API Key Env Var (GOOGLE_API_KEY), Single-Image CLI Workflow (main.py), XHS Single & Batch Wallpaper Workflow, README_zh.md Chinese Workflow Guide

### Community 116 - "manager_gallery.py"
Cohesion: 0.31
Nodes (5): GalleryImage, read_json(), saved_images(), render_image_prompt(), PromptTests

### Community 117 - ".__init__"
Cohesion: 0.29
Nodes (3): CollectorStats, create_trends_backend(), TrendsBackend

### Community 118 - "FilenameAndCsvTests"
Cohesion: 0.39
Nodes (4): FilenameError, map_upload_filename(), validate_unique_filenames(), FilenameAndCsvTests

### Community 119 - "build_upload_command"
Cohesion: 0.47
Nodes (3): build_upload_command(), upload_draft(), upload_video_draft()

### Community 122 - "Standalone Missing-Rembg Backfill Script"
Cohesion: 0.40
Nodes (3): Adobe Stock Batch Manager Desktop Front End, Remove Background Only Script Implementation Plan, Compare Metadata Models Implementation Plan

## Ambiguous Edges - Review These
- `Legacy Vertex AI API Key Env Var (GOOGLE_API_KEY)` → `Vertex AI Authentication & Multi-Provider Metadata Policy`  [AMBIGUOUS]
  READMD_zh.md · relation: conceptually_related_to

## Knowledge Gaps
- **9 isolated node(s):** `H-Drive Output Directory Junction Migration`, `Versioned Schemas & Strict Prompt/Metadata Validators`, `Adobe Performance Snapshot Importer`, `Dual Human-Readable & JSON Session Telemetry`, `NVIDIA NIM Metadata Provider Implementation Plan` (+4 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 548 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **27 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Registry` connect `Registry` to `test_stock_pipeline.py`, `.get_asset`, `ManagerTests`, `sample_model_metadata`, `managed_dreamstime.py`, `.process_asset`, `Registry`, `run_recovery`, `Adobe Rejections to Dreamstime`, `Planner & CLI Usage Integration Tests`, `managed_adobe.py`, `batch_manager.py`, `run_lanes`, `run_manager`, `GFlow Safety & Failure Tracking`, `json`, `collect_statistics`, `manager_lanes.py`, `sample_model_metadata`, `read_gflow_profile_cooldowns`, `3. 核心枢纽节点（God Nodes）`, `QueueClaims`, `test_gflow_profiles.py`, `.test_gflow_resumes_after_upscale_failure_and_cooldown`, `FilenameAndCsvTests`, `asset_ranges.py`?**
  _High betweenness centrality (0.053) - this node is a cross-community bridge._
- **Are the 36 inferred relationships involving `Registry` (e.g. with `3. 核心枢纽节点（God Nodes）` and `mark_batch_uploaded_draft()`) actually correct?**
  _`Registry` has 36 INFERRED edges - model-reasoned connections that need verification._
- **What connects `H-Drive Output Directory Junction Migration`, `Versioned Schemas & Strict Prompt/Metadata Validators`, `Adobe Performance Snapshot Importer` to the rest of the system?**
  _9 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `cli_usage.py` be split into smaller, more focused modules?**
  _Cohesion score 0.06292749658002736 - nodes in this community are weakly interconnected._
- **Why does `Desktop` connect `Desktop GUI Task & Log Controls` to `Video Queue & GFlow Auth`, `stock_batch_manager.py`, `Planner Tab File Browsers`, `Desktop Cron Scheduler Tab UI`, `batch_manager.py`, `.test_dreamstime_saved_script_assets_are_selectable_without_generation`, `GFlow Safety & Failure Tracking`, `Desktop Manager Queue Handoff`, `.test_add_from_idle_preview_starts_first_task_after_worker_exits`, `Queue Preview Filter Controls`, `Desktop Progress Panel Widget`, `GFlowPacing`, `Generated Image Gallery Widget`, `.append`, `3. 核心枢纽节点（God Nodes）`, `Cron Scheduler GUI CRUD Tests`, `LocalStockPipeline`, `load_metadata_chain_config`?**
  _High betweenness centrality (0.049) - this node is a cross-community bridge._
- **Are the 6 inferred relationships involving `ManagerTests` (e.g. with `3. 核心枢纽节点（God Nodes）` and `GFlowDeferred`) actually correct?**
  _`ManagerTests` has 6 INFERRED edges - model-reasoned connections that need verification._

### Low-confidence Hints
_AMBIGUOUS edges — the extractor was unsure. Verify before acting on these._

- **What is the exact relationship between `Legacy Vertex AI API Key Env Var (GOOGLE_API_KEY)` and `Vertex AI Authentication & Multi-Provider Metadata Policy`?**
  _Edge tagged AMBIGUOUS (relation: conceptually_related_to) - confidence is low._