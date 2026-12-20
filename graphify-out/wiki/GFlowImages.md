# GFlowImages

> God node · 73 connections · `stock_pipeline/gflow_image.py`

**Community:** [GFlow Multi-Profile Image Routing](GFlow_Multi-Profile_Image_Routing.md)

## Connections by Relation

### calls
- [run_recovery()](run_recovery.md) `EXTRACTED`
- [run_manager()](run_manager.md) `EXTRACTED`
- main() `EXTRACTED`
- .test_orchestrator_only_runs_minimax_when_all_4_profiles_fail() `EXTRACTED`
- .test_standing_project_reuse_discovery_pinning_stale_invalidation_and_flag_fallback() `EXTRACTED`
- .test_per_profile_pacing_cooldown_rotates_immediately_and_waits_only_when_all_resting() `EXTRACTED`
- .test_retiring_nano_pro_warning_cron_defaults_and_gui_quota_pacing_pills() `EXTRACTED`
- .test_direct_http_routing_matrix_and_thinking_level_guard() `EXTRACTED`
- .test_403_degrades_4_to_3_to_2_to_1_then_minimax_fallback_and_recovers_after_cooldown() `EXTRACTED`
- .test_exit_47_quota_exit_46_consent_and_bare_exit_22_classification() `EXTRACTED`
- .test_per_profile_cooldown_persists_across_worker_restarts_and_migrates_legacy_format() `EXTRACTED`
- .test_json_output_pins_project_without_project_list_and_retried_adds_waf_cushion() `EXTRACTED`
- .test_403_exponential_backoff_and_post_cooldown_probe_lifecycle() `EXTRACTED`
- .test_gflow_waits_then_stops_for_the_run_after_repeated_unusual_activity() `EXTRACTED`
- .test_thinking_control_unavailable_is_tracked_per_profile() `EXTRACTED`
- .test_anti_waf_env_vars_and_patchright_exit_24_auto_fallback() `EXTRACTED`
- .test_each_image_uses_same_randomly_picked_profile_for_t2i_and_2k_upscale() `EXTRACTED`
- .test_gflow_pacing_counts_only_finished_upscales_and_can_stop_during_pause() `EXTRACTED`
- .test_upscale_falls_back_to_env_profile_when_cli_rejects_upscale_profile_flag() `EXTRACTED`
- .test_post_submit_timeout_stops_before_retry_or_fallback() `EXTRACTED`
- *…and 4 more `calls` connection(s) not listed (lowest-degree first to go)*

### contains
- gflow_image.py `EXTRACTED`

### imports
- batch_manager.py `EXTRACTED`
- manager_stats.py `EXTRACTED`
- test_batch_manager.py `EXTRACTED`
- orchestrator.py `EXTRACTED`
- run_stock_pipeline.py `EXTRACTED`
- test_gflow_profiles.py `EXTRACTED`

### method
- .generate() `EXTRACTED`
- ._generate_with_profile() `EXTRACTED`
- ._run() `EXTRACTED`
- ._generate_multi_profile() `EXTRACTED`
- .profile_snapshots() `EXTRACTED`
- ._wait_until() `EXTRACTED`
- .__init__() `EXTRACTED`
- ._record_run_telemetry() `EXTRACTED`
- ._refresh_profiles() `EXTRACTED`
- ._run_with_engine_fallback() `EXTRACTED`
- ._resolve_profile_project() `EXTRACTED`
- ._pin_profile_project() `EXTRACTED`
- ._capture_profile_project() `EXTRACTED`
- ._is_unknown_option() `EXTRACTED`
- ._run_profile_upscale() `EXTRACTED`
- ._read_2k_image() `EXTRACTED`
- ._wait_for_resting_profiles() `EXTRACTED`
- .switched_to_local() `EXTRACTED`
- ._invalidate_profile_project() `EXTRACTED`
- ._run_with_activity_retry() `EXTRACTED`
- *…and 12 more `method` connection(s) not listed (lowest-degree first to go)*

### references
- 3. 核心枢纽节点（God Nodes） `INFERRED`
- .__init__() `EXTRACTED`

### uses
- [ManagerTests](ManagerTests.md) `INFERRED`
- [StockPipeline](StockPipeline.md) `INFERRED`
- DesktopGuiMultiProfileTests `INFERRED`
- GFlowAntiWafTests `INFERRED`
- GFlowMultiProfileRotationTests `INFERRED`
- GFlow0120ImprovementsTests `INFERRED`
- CliLanesAndRecoveryWiringTests `INFERRED`
- OrchestratorMultiProfileFallbackTests `INFERRED`

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*