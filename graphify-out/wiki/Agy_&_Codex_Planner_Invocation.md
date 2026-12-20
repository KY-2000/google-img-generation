# Agy & Codex Planner Invocation

> 16 nodes

## Key Concepts

- **invoke_agy_planner()** (13 connections) — `stock_pipeline/queue_planner.py`
- **invoke_codex_planner()** (12 connections) — `stock_pipeline/queue_planner.py`
- **inspect_cli_help()** (10 connections) — `stock_pipeline/queue_planner.py`
- **PlannerCancelledError** (8 connections) — `stock_pipeline/queue_planner.py`
- **PlannerError** (8 connections) — `stock_pipeline/queue_planner.py`
- **.test_planner_invokers_pass_model_and_effort_and_fallback_cleanly()** (6 connections) — `tests/test_cli_models.py`
- **_run_cancellable_command()** (5 connections) — `stock_pipeline/queue_planner.py`
- **CompletedProcess** (5 connections)
- **_should_use_brief_file()** (2 connections) — `stock_pipeline/queue_planner.py`
- **_build_cmd()** (1 connections) — `stock_pipeline/queue_planner.py`
- **_build_cmd()** (1 connections) — `stock_pipeline/queue_planner.py`
- **fake_agy_ok()** (1 connections) — `tests/test_cli_models.py`
- **fake_codex_ok()** (1 connections) — `tests/test_cli_models.py`
- **RuntimeError** (1 connections)
- **Raised when the local planner CLI fails or returns invalid output.** (1 connections) — `stock_pipeline/queue_planner.py`
- **Raised when a planning run is cancelled by the user.** (1 connections) — `stock_pipeline/queue_planner.py`

## Relationships

- [Queue Planner & Trends Helpers](Queue_Planner_&_Trends_Helpers.md) (17 shared connections)
- [CLI Model Discovery & Prefs](CLI_Model_Discovery_&_Prefs.md) (5 shared connections)
- [Community 4](Community_4.md) (3 shared connections)
- [Community 0](Community_0.md) (2 shared connections)
- [Community 49](Community_49.md) (1 shared connections)
- [Creative Style & Motion Catalogs](Creative_Style_&_Motion_Catalogs.md) (1 shared connections)
- [Planner Tab File Browsers](Planner_Tab_File_Browsers.md) (1 shared connections)
- [Community 96](Community_96.md) (1 shared connections)
- [Community 92](Community_92.md) (1 shared connections)

## Source Files

- `stock_pipeline/queue_planner.py`
- `tests/test_cli_models.py`

## Audit Trail

- EXTRACTED: 51 (94%)
- INFERRED: 3 (6%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*