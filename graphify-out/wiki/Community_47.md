# Community 47

> 16 nodes

## Key Concepts

- **.generate()** (31 connections) — `stock_pipeline/gflow_image.py`
- **.profile_snapshots()** (12 connections) — `stock_pipeline/gflow_image.py`
- **GFlowMultiProfileRotationTests** (9 connections) — `tests/test_gflow_profiles.py`
- **.test_403_degrades_4_to_3_to_2_to_1_then_minimax_fallback_and_recovers_after_cooldown()** (9 connections) — `tests/test_gflow_profiles.py`
- **.test_gflow_waits_then_stops_for_the_run_after_repeated_unusual_activity()** (7 connections) — `tests/test_batch_manager.py`
- **.test_each_image_uses_same_randomly_picked_profile_for_t2i_and_2k_upscale()** (7 connections) — `tests/test_gflow_profiles.py`
- **.test_post_submit_timeout_stops_before_retry_or_fallback()** (5 connections) — `tests/test_gflow_profiles.py`
- **.test_unavailable_model_does_not_rotate_or_cool_down_profiles()** (5 connections) — `tests/test_gflow_profiles.py`
- **.test_nano3_uses_native_original_with_or_without_profiles()** (4 connections) — `tests/test_gflow_profiles.py`
- **fake_run()** (3 connections) — `tests/test_gflow_profiles.py`
- **native_output()** (3 connections) — `tests/test_gflow_profiles.py`
- **.test_gflow_images_allow_fallback_false_raises_instead_of_returning_none()** (3 connections) — `tests/test_queue_planner.py`
- **reject()** (1 connections) — `tests/test_batch_manager.py`
- **wait()** (1 connections) — `tests/test_batch_manager.py`
- **fake_choice()** (1 connections) — `tests/test_gflow_profiles.py`
- **fake_pick()** (1 connections) — `tests/test_gflow_profiles.py`

## Relationships

- [Community 70](Community_70.md) (30 shared connections)
- [GFlow Multi-Profile Image Routing](GFlow_Multi-Profile_Image_Routing.md) (19 shared connections)
- [Community 88](Community_88.md) (2 shared connections)
- [Community 1](Community_1.md) (1 shared connections)
- [Community 74](Community_74.md) (1 shared connections)
- [Pipeline Orchestrator & Lanes](Pipeline_Orchestrator_&_Lanes.md) (1 shared connections)
- [Community 9](Community_9.md) (1 shared connections)
- [Community 14](Community_14.md) (1 shared connections)
- [Community 45](Community_45.md) (1 shared connections)
- [Community 84](Community_84.md) (1 shared connections)

## Source Files

- `stock_pipeline/gflow_image.py`
- `tests/test_batch_manager.py`
- `tests/test_gflow_profiles.py`
- `tests/test_queue_planner.py`

## Audit Trail

- EXTRACTED: 40 (50%)
- INFERRED: 40 (50%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*