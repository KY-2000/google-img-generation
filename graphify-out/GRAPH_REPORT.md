# Graph Report - google-img-generation  (2026-12-20)

## Corpus Check
- 133 files · ~216,211 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 6 file(s) not represented in the graph (top: (none) 3, .csv 1, .ico 1)

## Summary
- 2703 nodes · 8645 edges · 106 communities (80 shown, 26 thin omitted)
- Extraction: 92% EXTRACTED · 8% INFERRED · 0% AMBIGUOUS · INFERRED: 712 edges (avg confidence: 0.86)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `d9c5a999`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- cli_usage.py
- json
- Video Queue & GFlow Auth
- adopt_existing_finder_run
- cli_metadata.py
- BigQueryBillingReconciler
- subprocess
- Queue Planner & Trends Helpers
- GFlow Video Generation
- stock_batch_manager.py
- sample_model_metadata
- xhs_wallpaper_batch_workflow.py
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
- Stock Video Generator & GFlow Image
- Planner Tab File Browsers
- main.py
- Queue State & Asset Inspection
- Prompt Templates & Dreamstime Taxonomy
- Creative Style & Motion Catalogs
- Google Trends Collector CLI
- UsageLedger
- Adobe Rejections to Dreamstime
- Windows Task Scheduler Backend
- Cron Job Runner & GFlow Prefs
- Planner & CLI Usage Integration Tests
- Repository Rules & Project READMEs
- GFlow Multi-Profile Image Routing
- Desktop Cron Scheduler Tab UI
- inspect_video
- Metadata Chain Dialog UI
- Google Trends RSS Annotation
- Main Retry & Timestamp Utilities
- OS Scheduler Backend Interface
- .generate
- Adobe Stock Playwright Uploader
- new_run_dir
- Batch Manager Run Loop
- .generate
- Google Trends Retry & Circuit Breaker
- run_monitored_cli.py
- Adobe Rejected Dreamstime Playwright
- Stock Metadata Schema Validation
- run_local_image_test
- Statistics & Recovery Tab UI
- .start_planning
- GFlow Safety & Failure Tracking
- main
- manager_queues.py
- Desktop Manager Queue Handoff
- Clean Main Git Sync & Privacy
- Queue Preview Filter Controls
- Cron Job Schedule Persistence
- Adobe Managed Upload & Draft Adapter
- Linux Crontab Scheduler Backend
- Metadata Fallback & Dreamstime Recovery
- Desktop Progress Panel Widget
- .test_example_queue_passes_dry_run_and_end_to_end_pipeline
- GFlow Profile Project Resolution
- GFlowVideoPacing
- GFlowPacing
- Local SD-CLI Memory Budget & Retry
- Agy & Codex Planner Invocation
- Generated Image Gallery Widget
- ._run
- Any
- Google API Usage Callback Tracking
- discover_gflow_executable
- .refresh_metadata_chain_ui
- Windows Edge File Permission Helper
- Node Package & Playwright Manifest
- Dreamstime Upload History Scraper
- read_gflow_profile_cooldowns
- compact_trends_reports
- parse_args
- 3. 核心枢纽节点（God Nodes）
- cli_usage_report.py
- Google Trends Keyword Batching
- parse_gflow_generation_output
- RunFlowTests
- open_desktop_target
- Windows Forms Manager Launcher
- estimate_cost_usd
- parse_metadata_response
- Cron Scheduler GUI CRUD Tests
- Google Trends Backend Protocol
- .validate
- .detect_gflow_profiles
- Daily Stock Pipeline PowerShell Runner
- test_google_trends.py

## God Nodes (most connected - your core abstractions)
1. `Registry` - 143 edges
2. `ManagerTests` - 102 edges
3. `Desktop` - 86 edges
4. `StockPipeline` - 83 edges
5. `run_recovery()` - 80 edges
6. `run_manager()` - 79 edges
7. `GFlowImages` - 73 edges
8. `PlannerTab` - 71 edges
9. `plan_stock_queue()` - 67 edges
10. `sample_model_metadata()` - 55 edges

## Surprising Connections (you probably didn't know these)
- `3. 核心枢纽节点（God Nodes）` --references--> `Desktop`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_batch_manager.py
- `3. 核心枢纽节点（God Nodes）` --references--> `run_manager()`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/batch_manager.py
- `3. 核心枢纽节点（God Nodes）` --references--> `CronJob`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/cron_scheduler.py
- `3. 核心枢纽节点（God Nodes）` --references--> `GFlowImages`  [INFERRED]
  docs/GRAPHIFY_ARCHITECTURE.md → stock_pipeline/gflow_image.py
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

## Communities (106 total, 26 thin omitted)

### Community 0 - "cli_usage.py"
Cohesion: 0.11
Nodes (34): _accumulate_bucket(), _aggregate_records_by_window(), _new_group(), append_project_ledger(), _as_float(), _as_int(), build_usage_summary(), compact_queue_usage_meta() (+26 more)

### Community 1 - "json"
Cohesion: 0.07
Nodes (26): extract_google_usage(), _value(), GFlowDeferred, generate_original_image(), save_original_image(), inspect_image(), preview_size(), GalleryImage (+18 more)

### Community 2 - "Video Queue & GFlow Auth"
Cohesion: 0.07
Nodes (15): connect(), log(), open_adobe_sign_in(), validate_cdp(), execute_video_draft_upload_only(), inspect_video_queue_state(), list_video_queue_files(), _resolve_media_path() (+7 more)

### Community 3 - "adopt_existing_finder_run"
Cohesion: 0.12
Nodes (8): _adobe_uploaded_indexes(), adopt_existing_finder_run(), dreamstime_sources(), import_performance_csv(), asset_config(), verify_asset_identity(), CandidateRegistryTests, main()

### Community 4 - "cli_metadata.py"
Cohesion: 0.08
Nodes (23): active_metadata_chain_ids(), CliMetadataError, default_metadata_chain_config(), expand_metadata_chain_routes(), _extract_metadata_json_string(), format_metadata_chain_short(), generate_agy_cli_metadata_text(), generate_codex_cli_metadata_text() (+15 more)

### Community 5 - "BigQueryBillingReconciler"
Cohesion: 0.18
Nodes (8): main(), parse_args(), BigQueryBillingReconciler, reconcile_summary_file(), reconcile_usage_directory(), resolve_bq_command(), BigQueryBillingReconcilerTests, runner()

### Community 6 - "subprocess"
Cohesion: 0.44
Nodes (6): build_upload_command(), upload_draft(), upload_video_draft(), validate_batch_ready_for_upload(), scan_rejected_images(), ensure_edge_cdp()

### Community 7 - "Queue Planner & Trends Helpers"
Cohesion: 0.07
Nodes (53): should_relax_cartoon_animal_avoid(), now_kl_iso(), now_kl_stamp(), write_json_atomic(), _apply_planner_filename_prefix(), _assemble_and_validate_image_queue(), _assemble_and_validate_video_queue(), build_icon_set_prompt() (+45 more)

### Community 9 - "stock_batch_manager.py"
Cohesion: 0.06
Nodes (32): main(), has_generated_image(), model_call_rows(), QueueState, upload_process(), validate_test_queue(), write_report(), describe_gflow_route_hint() (+24 more)

### Community 10 - "sample_model_metadata"
Cohesion: 0.09
Nodes (16): metadata(), metadata(), metadata(), metadata(), MetadataChainFallbackPipelineTests, fake_meta(), fake_video_meta(), CliLanesAndRecoveryWiringTests (+8 more)

### Community 11 - "xhs_wallpaper_batch_workflow.py"
Cohesion: 0.05
Nodes (43): resolve_metadata_model_alias(), ModelAliasTests, XhsBatchCsvTests, XhsBatchDiscoveryTests, XhsBatchWorkflowTests, XhsConfigTests, XhsInputTests, XhsPromptTests (+35 more)

### Community 12 - "Batch Manager & Pipeline Docs"
Cohesion: 0.06
Nodes (26): Adobe Stock Batch Manager Guide, Batch Manager Adobe Rejects to Dreamstime Workflow, Adobe Stock Batch Manager Desktop Front End, Dreamstime FTP & Uploads History Verification, Cloud, Local MiniMax H3 & Dual-Route Production, Sequential Multi-Platform Run Queue & Offline Test Mode, Cross-Platform Scheduled Cron Jobs, H-Drive Output Directory Junction Migration (+18 more)

### Community 13 - "CLI Model Discovery & Prefs"
Cohesion: 0.12
Nodes (25): _dedupe_models(), default_planner_cli_prefs(), _default_tool_state(), get_cli_model_choices(), _load_agy_plugin_catalog_fallback(), load_cli_models_state(), normalize_cli_effort(), _normalize_display_to_agy_slug() (+17 more)

### Community 14 - "ManagerTests"
Cohesion: 0.06
Nodes (4): preview_queues(), ManagerTests, append(), gflow()

### Community 15 - "XHS Playwright Downloader"
Cohesion: 0.12
Nodes (41): actionCooldown(), assertNoPlatformWarning(), changedValidFolders(), chooseAllLoadedNotes(), clickByText(), clickFirstVisible(), clickLikelyDownloaderFloatingButton(), clickOptionLike() (+33 more)

### Community 16 - "sample_model_metadata"
Cohesion: 0.08
Nodes (29): reserve_image(), process(), preserve_if_deferred(), process_worker(), process_batch(), process_one_asset(), Registry, DesktopStatsTabUITests (+21 more)

### Community 17 - "managed_dreamstime.py"
Cohesion: 0.08
Nodes (31): simulate_upload_progress(), log_stage(), simulated_history_progress(), simulated_reader(), build_adobe_csv(), read_adobe_csv(), validate_csv_images(), validate_csv_videos() (+23 more)

### Community 18 - "Pipeline Orchestrator & Lanes"
Cohesion: 0.10
Nodes (7): AssetLogger, _RejectionMetadata, LocalStockPipeline, make_local_pipeline(), StockPipeline, begin_image(), request_metadata()

### Community 19 - "Registry"
Cohesion: 0.08
Nodes (13): mark_batch_uploaded_draft(), InvalidTransition, PerformanceImportTests, sample_queue(), CommercialBackgroundTests, generate(), PipelineIsolationTests, generate_image() (+5 more)

### Community 20 - "generate_local_image_bytes"
Cohesion: 0.13
Nodes (9): local_fallback_generate(), _local_fallback_generate(), stop_generation(), generate_local_image_bytes(), emit_update(), handle_line(), local_dimensions(), LocalGenerationStopped (+1 more)

### Community 21 - "Desktop GUI Task & Log Controls"
Cohesion: 0.12
Nodes (3): Desktop, close_preview(), save_gflow_fallback_pref()

### Community 22 - "Stock Video Generator & GFlow Image"
Cohesion: 0.29
Nodes (8): _build_metadata_client(), generate_validated_video_metadata(), load_video_queue(), normalize_and_validate_queue(), _resolve_optional_path(), _resolve_reference_images(), run_video_queue(), sanitize_video_metadata_tags()

### Community 24 - "main.py"
Cohesion: 0.05
Nodes (68): build_metadata_client(), main(), parse_args(), build_client(), build_ffmpeg_command(), build_gemini_developer_client(), build_global_vertex_client(), build_google_client() (+60 more)

### Community 25 - "Queue State & Asset Inspection"
Cohesion: 0.22
Nodes (16): completed_count(), dreamstime_log(), dreamstime_progress(), finish_asset(), _local_fallback_generate(), log(), log_adobe(), overview() (+8 more)

### Community 26 - "Prompt Templates & Dreamstime Taxonomy"
Cohesion: 0.08
Nodes (19): Dreamstime Holidays Categories, Dreamstime Illustrations & Clipart Categories, Dreamstime Category Taxonomy, Dreamstime Web Design Graphics Categories, Icon Set Image Prompt Template v1, Image Metadata & Boolean QC JSON Schema, Adobe Stock Image Metadata Prompt v2, Commercial Background Queue Item Schema (+11 more)

### Community 27 - "Creative Style & Motion Catalogs"
Cohesion: 0.09
Nodes (26): format_cli_models_report(), build_creative_guidance(), format_catalog_listing(), format_preset_label(), get_camera_motion_choices(), get_subject_motion_choices(), get_visual_style_choices(), load_camera_motions_catalog() (+18 more)

### Community 28 - "Google Trends Collector CLI"
Cohesion: 0.21
Nodes (10): GoogleTrendsCollector, normalize_keywords(), FetchGoogleTrendsCLITests, format_presets(), format_summary(), load_keywords_file(), main(), parse_args() (+2 more)

### Community 30 - "Adobe Rejections to Dreamstime"
Cohesion: 0.13
Nodes (13): AdobeRejection, build_dreamstime_row(), LocalAsset, parse_adobe_rejections(), prepare_manifest(), resolve_local_asset(), stage_manifest_images(), DreamstimeRejectionTests (+5 more)

### Community 31 - "Windows Task Scheduler Backend"
Cohesion: 0.18
Nodes (11): build_windows_list_script(), build_windows_register_script(), build_windows_unregister_script(), _default_run_cmd(), format_next_run_zh(), _ps_encoded_command(), _ps_single_quote(), windows_task_name() (+3 more)

### Community 32 - "Cron Job Runner & GFlow Prefs"
Cohesion: 0.13
Nodes (11): _default_subprocess_run(), resolve_generation_dispatch(), resolve_target_platforms(), run_cron_job(), log(), format_schedule_summary(), format_weekdays_zh(), get_cron_job() (+3 more)

### Community 33 - "Planner & CLI Usage Integration Tests"
Cohesion: 0.07
Nodes (18): CliUsageParsingTests, MachineSessionScannerAndLimitsTests, PlannerAndCliUsageIntegrationTests, fake_run(), fake_run(), _copy_repo_contracts(), ManualPlannerAndGuiHandoffTests, fake_run() (+10 more)

### Community 34 - "Repository Rules & Project READMEs"
Cohesion: 0.16
Nodes (18): Designer 4-Icon-Per-Image Queue Standard (Route A), AGENTS.md Repository Production Rules, Adobe Stock 21-Category Numeric Taxonomy (category-code.txt), Adobe Stock Bulk Metadata CSV Specification (csv-format.txt), READMD_zh.md Legacy Chinese CLI Guide, Legacy Vertex AI API Key Env Var (GOOGLE_API_KEY), Adobe Rejected Assets to Dreamstime Workflow, Adobe Stock Batch Manager (Windows) (+10 more)

### Community 35 - "GFlow Multi-Profile Image Routing"
Cohesion: 0.14
Nodes (4): _compact_error(), GFlowImages, _build_t2i_args(), _exec_t2i()

### Community 37 - "inspect_video"
Cohesion: 0.26
Nodes (8): _extract_probe_metrics(), inspect_video(), is_allowed_fps(), nearest_allowed_fps(), parse_frame_rate(), probe_video(), _sample_probe(), VideoQCTests

### Community 38 - "Metadata Chain Dialog UI"
Cohesion: 0.17
Nodes (16): open_metadata_chain_dialog(), _apply_preset(), _move(), _on_tree_click(), _populate_cli_model_pickers(), _refresh(), _run_model_scan(), _worker() (+8 more)

### Community 40 - "Google Trends RSS Annotation"
Cohesion: 0.14
Nodes (10): annotate_rss_items(), _child_text(), classify_rss_item(), is_rate_limit_error(), _local_tag(), now_kl(), parse_approx_traffic(), _parse_interest_dataframe() (+2 more)

### Community 41 - "Main Retry & Timestamp Utilities"
Cohesion: 0.40
Nodes (5): iso_timestamp(), round_duration(), run_step_with_retries(), run_step_with_timing(), RunLogger

### Community 42 - "OS Scheduler Backend Interface"
Cohesion: 0.19
Nodes (6): BaseOSchedulerBackend, build_macos_plist_dict(), get_os_scheduler_backend(), macos_agent_label(), MacOSLaunchdBackend, resolve_python_executable()

### Community 43 - ".generate"
Cohesion: 0.25
Nodes (6): _extract_media_id(), _find_exported_video(), GFlowVideoResult, validate_video_generation_request(), generate(), generate()

### Community 44 - "Adobe Stock Playwright Uploader"
Cohesion: 0.16
Nodes (22): playwright, clickFirstVisible(), ensureCheckbox(), imageUploadTransport(), loadPlaywright(), main(), makeLogger(), nextRunDir() (+14 more)

### Community 45 - "new_run_dir"
Cohesion: 0.07
Nodes (29): QueuedTask, reviewed_selection(), RunSettings, simulate_asset_progress(), TaskDraft, worker(), emit(), log() (+21 more)

### Community 46 - "Batch Manager Run Loop"
Cohesion: 0.19
Nodes (17): run_manager(), checkpoint(), dreamstime_log(), dreamstime_progress(), finish_asset(), log(), log_adobe(), overview() (+9 more)

### Community 47 - ".generate"
Cohesion: 0.18
Nodes (3): GFlowMultiProfileRotationTests, fake_run(), native_output()

### Community 49 - "run_monitored_cli.py"
Cohesion: 0.21
Nodes (7): CliUsageTracker, _extract_agy_display_text(), _extract_flag_value(), _has_any_flag(), main(), parse_args(), run_monitored_command()

### Community 50 - "Adobe Rejected Dreamstime Playwright"
Cohesion: 0.20
Nodes (16): chunkFilesBySize(), fillRequired(), findField(), isEligible(), main(), modulePath, parseArgs(), parseSubmittedAt() (+8 more)

### Community 51 - "Stock Metadata Schema Validation"
Cohesion: 0.11
Nodes (7): FilenameError, map_upload_filename(), validate_unique_filenames(), validate_metadata(), FilenameAndCsvTests, MetadataTests, sample_metadata()

### Community 52 - "run_local_image_test"
Cohesion: 0.24
Nodes (8): apply_local_memory_budgets(), _env_value(), is_local_oom_line(), local_command(), local_memory_budgets(), run_local_image_test(), on_line(), progress()

### Community 53 - "Statistics & Recovery Tab UI"
Cohesion: 0.09
Nodes (13): collect_statistics(), format_time_window_label(), _in_window(), _parse_timestamp(), _report_timestamp(), _scan_legacy_report_model_calls(), absorb(), _format_rate() (+5 more)

### Community 55 - "GFlow Safety & Failure Tracking"
Cohesion: 0.20
Nodes (9): clear_failed_selection(), load_gflow_profile_switch_pref(), load_gflow_profiles_pref(), load_gflow_safety_pref(), save_failed_selection(), save_gflow_profile_switch_pref(), save_gflow_profiles_pref(), save_gflow_safety_pref() (+1 more)

### Community 57 - "manager_queues.py"
Cohesion: 0.06
Nodes (32): conversion_time_iso(), convert_candidates(), derive_run_id(), write_queue_atomic(), CandidateContractError, load_finder_candidates(), _normalize_text(), validate_finder_candidates() (+24 more)

### Community 58 - "Desktop Manager Queue Handoff"
Cohesion: 0.17
Nodes (4): confirm(), load_gflow_fallback_pref(), close_window(), fake_thread()

### Community 59 - "Clean Main Git Sync & Privacy"
Cohesion: 0.16
Nodes (7): push(), git_sync(), git(), _manager_git(), _name_status(), push_to_main(), GitAndPrivacyTests

### Community 60 - "Queue Preview Filter Controls"
Cohesion: 0.20
Nodes (14): apply_filter(), click_status(), matches_status(), matching_files(), select_filtered(), select_lane(), show_details(), sort_by_date() (+6 more)

### Community 61 - "Cron Job Schedule Persistence"
Cohesion: 0.21
Nodes (8): compute_next_run(), CronJob, delete_cron_job(), load_cron_jobs(), save_cron_jobs(), update_cron_job_run_state(), upsert_cron_job(), _reverse_map()

### Community 62 - "Adobe Managed Upload & Draft Adapter"
Cohesion: 0.18
Nodes (7): paginatedAdapter(), CATEGORY_NAMES, createAdobeDraftAdapter(), durableJson(), managedDraftUpload(), readRecord(), recordNewAttempt()

### Community 63 - "Linux Crontab Scheduler Backend"
Cohesion: 0.19
Nodes (8): build_linux_cron_lines(), LinuxCrontabBackend, merge_linux_crontab(), _completed(), CronSchedulerUnitTests, fake_run(), fake_run(), fake_subproc()

### Community 67 - ".test_example_queue_passes_dry_run_and_end_to_end_pipeline"
Cohesion: 0.22
Nodes (5): GenerateStockVideosCLITests, fake_inspect(), fake_meta(), generate(), _valid_metadata_json()

### Community 68 - "GFlow Profile Project Resolution"
Cohesion: 0.14
Nodes (4): discover_gflow_profile_project(), _extract_project_id_from_json(), GFlowProfileState, write_gflow_profile_projects()

### Community 69 - "GFlowVideoPacing"
Cohesion: 0.15
Nodes (5): GFlowVideoPacing, execute_video_queue_run(), _worker(), GFlowVideoRunnerTests, main()

### Community 70 - "GFlowPacing"
Cohesion: 0.11
Nodes (24): GFlowPacing, _arg_value(), DesktopGuiMultiProfileTests, fake_run(), fake_run(), fake_run(), pick_next(), GFlow0120ImprovementsTests (+16 more)

### Community 71 - "Local SD-CLI Memory Budget & Retry"
Cohesion: 0.14
Nodes (3): run_sd_cli(), LocalImageTestTests, generate()

### Community 72 - "Agy & Codex Planner Invocation"
Cohesion: 0.18
Nodes (7): inspect_cli_help(), invoke_agy_planner(), invoke_codex_planner(), PlannerCancelledError, PlannerError, _run_cancellable_command(), _should_use_brief_file()

### Community 74 - "._run"
Cohesion: 0.11
Nodes (10): FlowCapabilityUnavailable, FlowImageModelUnavailable, FlowModelQuotaReached, FlowPatchrightUnavailable, FlowSubmitUncertain, FlowThinkingControlUnavailable, FlowUploadConsentRequired, _invoke() (+2 more)

### Community 75 - "Any"
Cohesion: 0.21
Nodes (6): _normalize_related_value(), _parse_related_queries_mapping(), _parse_related_table(), TrendspyBackend, TrendspygBackend, BackendAdaptersTests

### Community 76 - "Google API Usage Callback Tracking"
Cohesion: 0.26
Nodes (4): generate_image_bytes(), iter_inline_images(), ApiUsageCallbackTests, FinalImageSelectionTests

### Community 77 - "discover_gflow_executable"
Cohesion: 0.15
Nodes (7): discover_gflow_executable(), discover_gflow_profiles(), _extract_profile_names_from_json(), is_flow_403_or_activity_rejection(), _parse_json_candidates(), _parse_text_auth_list(), GFlowProfileParsingAndDetectionTests

### Community 78 - ".refresh_metadata_chain_ui"
Cohesion: 0.29
Nodes (3): _on_saved(), _on_scanned(), format_auto_chain_dropdown_label()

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
Cohesion: 0.24
Nodes (5): detect_gflow_patchright(), read_gflow_profile_cooldowns(), read_gflow_profile_projects(), _venv_has_patchright(), write_gflow_profile_cooldowns()

### Community 83 - "compact_trends_reports"
Cohesion: 0.25
Nodes (7): build_discover_highlights(), classify_rising_query(), is_rising_query_noise(), _numeric_rising_value(), compact_trends_reports(), _add_rising(), _add_top()

### Community 85 - "3. 核心枢纽节点（God Nodes）"
Cohesion: 0.18
Nodes (11): 1. 扫描概览与指标, 2. 系统架构拓扑, 3. 核心枢纽节点（God Nodes）, 4. 生成的知识图谱产物（`graphify-out/`）, 5. 常用查询与维护命令, 6. Git 提交自动触发机制, Graphify 知识图谱与仓库架构总览 (`google-img-generation`), 手动更新与导出 (+3 more)

### Community 86 - "cli_usage_report.py"
Cohesion: 0.27
Nodes (3): _apply_limit_updates(), main(), parse_args()

### Community 87 - "Google Trends Keyword Batching"
Cohesion: 0.29
Nodes (3): batch_keywords(), summarize_series(), GoogleTrendsHelpersTests

### Community 88 - "parse_gflow_generation_output"
Cohesion: 0.25
Nodes (5): GFlowRunMeta, parse_gflow_generation_output(), _parse_gflow_json_payload(), supports_gflow_direct_http(), _valid_uuid()

### Community 95 - "Google Trends Backend Protocol"
Cohesion: 0.25
Nodes (3): CollectorStats, create_trends_backend(), TrendsBackend

### Community 96 - ".validate"
Cohesion: 0.38
Nodes (3): new_job_id(), normalize_weekdays(), parse_times()

### Community 98 - "Daily Stock Pipeline PowerShell Runner"
Cohesion: 0.38
Nodes (3): Invoke-LoggedProcess(), Read-LaneCliUsage(), Write-Log()

### Community 101 - "test_google_trends.py"
Cohesion: 0.15
Nodes (4): FakeRateLimitError, FakeTrendsBackend, GoogleTrendsCollectorTests, _StubDataFrame

## Ambiguous Edges - Review These
- `Legacy Vertex AI API Key Env Var (GOOGLE_API_KEY)` → `Vertex AI Authentication & Multi-Provider Metadata Policy`  [AMBIGUOUS]
  READMD_zh.md · relation: conceptually_related_to

## Knowledge Gaps
- **9 isolated node(s):** `H-Drive Output Directory Junction Migration`, `Versioned Schemas & Strict Prompt/Metadata Validators`, `Adobe Performance Snapshot Importer`, `Dual Human-Readable & JSON Session Telemetry`, `NVIDIA NIM Metadata Provider Implementation Plan` (+4 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 518 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **26 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Registry` connect `sample_model_metadata` to `json`, `adopt_existing_finder_run`, `cli_metadata.py`, `subprocess`, `stock_batch_manager.py`, `sample_model_metadata`, `ManagerTests`, `Pipeline Orchestrator & Lanes`, `Registry`, `Adobe Rejections to Dreamstime`, `Planner & CLI Usage Integration Tests`, `new_run_dir`, `Batch Manager Run Loop`, `Stock Metadata Schema Validation`, `Statistics & Recovery Tab UI`, `GFlow Safety & Failure Tracking`, `main`, `manager_queues.py`, `3. 核心枢纽节点（God Nodes）`?**
  _High betweenness centrality (0.067) - this node is a cross-community bridge._
- **Are the 24 inferred relationships involving `Registry` (e.g. with `3. 核心枢纽节点（God Nodes）` and `mark_batch_uploaded_draft()`) actually correct?**
  _`Registry` has 24 INFERRED edges - model-reasoned connections that need verification._
- **What connects `H-Drive Output Directory Junction Migration`, `Versioned Schemas & Strict Prompt/Metadata Validators`, `Adobe Performance Snapshot Importer` to the rest of the system?**
  _9 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `cli_usage.py` be split into smaller, more focused modules?**
  _Cohesion score 0.10526315789473684 - nodes in this community are weakly interconnected._
- **Why does `GFlowImages` connect `GFlow Multi-Profile Image Routing` to `json`, `stock_batch_manager.py`, `sample_model_metadata`, `ManagerTests`, `Pipeline Orchestrator & Lanes`, `Registry`, `Batch Manager Run Loop`, `.generate`, `main`, `GFlow Profile Project Resolution`, `GFlowPacing`, `._run`, `read_gflow_profile_cooldowns`, `3. 核心枢纽节点（God Nodes）`, `parse_gflow_generation_output`, `.test_gflow_pacing_counts_only_finished_upscales_and_can_stop_during_pause`?**
  _High betweenness centrality (0.041) - this node is a cross-community bridge._
- **Are the 5 inferred relationships involving `ManagerTests` (e.g. with `3. 核心枢纽节点（God Nodes）` and `GFlowDeferred`) actually correct?**
  _`ManagerTests` has 5 INFERRED edges - model-reasoned connections that need verification._

### Low-confidence Hints
_AMBIGUOUS edges — the extractor was unsure. Verify before acting on these._

- **What is the exact relationship between `Legacy Vertex AI API Key Env Var (GOOGLE_API_KEY)` and `Vertex AI Authentication & Multi-Provider Metadata Policy`?**
  _Edge tagged AMBIGUOUS (relation: conceptually_related_to) - confidence is low._