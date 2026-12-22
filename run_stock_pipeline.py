#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import time
import re
from datetime import datetime, timezone
from pathlib import Path

import main as legacy
from stock_pipeline.adobe_uploader import (
    mark_batch_uploaded_draft,
    upload_draft,
    validate_batch_ready_for_upload,
)
from stock_pipeline.ai_usage import UsageLedger
from stock_pipeline.billing_reconciler import BigQueryBillingReconciler
from stock_pipeline.candidate_conversion import convert_candidates, write_queue_atomic
from stock_pipeline.contracts import load_topic_queue
from stock_pipeline.gflow_image import (
    DEFAULT_GFLOW_BROWSER_ENGINE,
    GFLOW_BROWSER_ENGINES,
    GFLOW_BROWSER_VISIBILITIES,
    GFLOW_FALLBACK_LOCAL,
    GFLOW_FALLBACK_MODES,
    GFLOW_FALLBACK_PAUSE,
    GFLOW_FALLBACK_VERTEX,
    GFLOW_LOCAL_FALLBACK_ENCODER,
    GFLOW_LOCAL_FALLBACK_QUANT,
    GFLOW_LOCAL_FALLBACK_RESOLUTION,
    GFLOW_MODELS,
    GFLOW_NANO3_MODEL,
    GFLOW_RETIRING_MODELS,
    GFLOW_TRANSPORT_AUTO,
    GFLOW_TRANSPORTS,
    GFLOW_VISIBILITY_AUTO,
    GFlowImages,
    GFlowPacing,
    build_gflow_client,
    describe_gflow_route_hint,
    parse_gflow_profiles,
)
from stock_pipeline.local_image_test import LOCAL_IMAGE_MODELS, generate_local_image_bytes
from stock_pipeline.metadata_generator import NIM_METADATA_PRESET
from stock_pipeline.queue_ids import prepare_queue_asset_ids
from stock_pipeline.logging import AssetLogger
from stock_pipeline.orchestrator import StockPipeline
from stock_pipeline.registry import Registry


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Stock Icon Pipeline V1.")
    gflow_defaults = GFlowPacing()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--queue", type=Path, help="Validated production Topic Queue JSON.")
    source.add_argument(
        "--candidates", type=Path,
        help="Finder Candidate JSON array to validate, register, convert, and run.",
    )
    parser.add_argument("--database", type=Path, default=Path("data/stock_pipeline.sqlite"))
    parser.add_argument("--max-workers", type=int, default=1)
    parser.add_argument(
        "--image-model", "--model", dest="image_model",
        type=legacy.resolve_image_model_alias, default="gemini-3-pro-image",
        help="Image model ID or alias (nanobanana21 / nanobanana2.1 / nano3). Nano Banana 3 uses Google Flow. "
             "Default: gemini-3-pro-image; overrides IMAGE_MODEL in .env for this CLI.",
    )
    parser.add_argument("--metadata-provider", choices=("google", "vertex", "gemini-developer", "openrouter", "nim"))
    parser.add_argument("--metadata-model")
    parser.add_argument("--skip-image-generation", action="store_true")
    parser.add_argument("--skip-metadata", action="store_true")
    parser.add_argument("--skip-staging", action="store_true")
    upload = parser.add_mutually_exclusive_group()
    upload.add_argument("--upload-draft", action="store_true", help="Upload the staged batch to Adobe Stock drafts.")
    upload.add_argument(
        "--upload-draft-dry-run", action="store_true",
        help="Validate the staged files and Playwright locally, without opening Adobe Stock.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Validate/register/build prompts without external calls.")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--force-image", action="store_true")
    parser.add_argument("--force-metadata", action="store_true")
    parser.add_argument("--cdp")
    parser.add_argument("--user-data-dir")
    parser.add_argument(
        "--upload-resume-after", type=int, default=0,
        help="Skip a verified prefix of images already uploaded to Adobe.",
    )
    parser.add_argument("--batch-id", help="Override the deterministic BATCH_<run> staging ID.")
    parser.add_argument(
        "--prefer-gflow", action="store_true",
        help="Try installed gflow CLI (2K upscale) first for supported models, falling back to Vertex AI API.",
    )
    parser.add_argument(
        "--gflow-only", action="store_true",
        help="Generate images via gflow CLI only; never silently fall back to paid Vertex AI API.",
    )
    parser.add_argument(
        "--gflow-fallback", choices=GFLOW_FALLBACK_MODES, default=GFLOW_FALLBACK_PAUSE,
        help="Behavior when all gflow profiles are cooling down (default: pause — stop cleanly and resume later without sleeping; 'local' switches to local MiniMax H3 4K; 'vertex' uses Vertex AI API).",
    )
    parser.add_argument(
        "--max-images", type=int, default=None,
        help="Maximum number of newly generated images in this run (existing images on disk do not count).",
    )
    parser.add_argument(
        "--gflow-upscale-min", type=int, default=gflow_defaults.upscale_min_seconds,
        help="Minimum wait in seconds before gflow 2K upscale (default: %(default)s).",
    )
    parser.add_argument(
        "--gflow-upscale-max", type=int, default=gflow_defaults.upscale_max_seconds,
        help="Maximum wait in seconds before gflow 2K upscale (default: %(default)s).",
    )
    parser.add_argument(
        "--gflow-pause-every", type=int, default=10,
        help="Pause 15-30 min after every N gflow images (default: 10; 0 disables batch pauses).",
    )
    parser.add_argument(
        "--gflow-profiles", default=None,
        help="Comma-separated gflow profile names for random rotation & per-profile 403 cooldown (e.g. p1,p2,p3,p4).",
    )
    parser.add_argument(
        "--gflow-profile-switch-min", type=int, default=gflow_defaults.profile_switch_min_minutes,
        help="Minimum random per-profile rest cooldown in minutes after each image (default: %(default)s; 0 disables).",
    )
    parser.add_argument(
        "--gflow-profile-switch-max", type=int, default=gflow_defaults.profile_switch_max_minutes,
        help="Maximum random per-profile rest cooldown in minutes after each image (default: %(default)s; 0 disables).",
    )
    parser.add_argument(
        "--gflow-browser-visibility", choices=GFLOW_BROWSER_VISIBILITIES, default=GFLOW_VISIBILITY_AUTO,
        help="gflow Chrome visibility policy (auto recommended for gflow 0.120+ direct_http headless; headed forces visible window; default: auto).",
    )
    parser.add_argument(
        "--gflow-browser-engine", choices=GFLOW_BROWSER_ENGINES, default=DEFAULT_GFLOW_BROWSER_ENGINE,
        help="gflow browser engine (patchright on Windows/Linux avoids Runtime.enable CDP leak; playwright on macOS; default: %(default)s).",
    )
    parser.add_argument(
        "--gflow-transport", choices=GFLOW_TRANSPORTS, default=GFLOW_TRANSPORT_AUTO,
        help="gflow transport strategy (auto or ui_automation; default: auto).",
    )
    parser.add_argument(
        "--gflow-no-reuse-project", action="store_true",
        help="Disable per-profile standing --project reuse (not recommended; increases project churn).",
    )
    args = parser.parse_args(argv)
    if args.gflow_profiles is not None:
        try:
            args.gflow_profiles = parse_gflow_profiles(args.gflow_profiles)
        except ValueError as exc:
            parser.error(str(exc))
    else:
        args.gflow_profiles = ()
    if args.max_workers < 1:
        parser.error("--max-workers must be at least 1")
    if args.max_images is not None and args.max_images < 1:
        parser.error("--max-images must be at least 1")
    if args.image_model.rsplit("/", 1)[-1] == GFLOW_NANO3_MODEL:
        args.gflow_only = True
    if args.gflow_only and args.gflow_fallback != GFLOW_FALLBACK_PAUSE:
        parser.error(f"--gflow-only cannot be combined with --gflow-fallback {args.gflow_fallback}")
    if args.gflow_only or args.gflow_fallback != GFLOW_FALLBACK_PAUSE or args.gflow_profiles:
        args.prefer_gflow = True
    if args.gflow_only and args.image_model.rsplit("/", 1)[-1] not in GFLOW_MODELS:
        parser.error(
            f"--gflow-only requires a gflow-supported model ({', '.join(sorted(GFLOW_MODELS))}), "
            f"got {args.image_model}"
        )
    if args.force_image and args.skip_image_generation:
        parser.error("--force-image cannot be combined with --skip-image-generation")
    if args.force_metadata and args.skip_metadata:
        parser.error("--force-metadata cannot be combined with --skip-metadata")
    if args.batch_id and not re.fullmatch(r"BATCH_[A-Za-z0-9_-]+", args.batch_id):
        parser.error("--batch-id must match ^BATCH_[A-Za-z0-9_-]+$")
    if args.upload_resume_after < 0:
        parser.error("--upload-resume-after must be nonnegative")
    if args.dry_run and (args.upload_draft or args.upload_draft_dry_run):
        parser.error("Adobe upload options require a staged batch; omit pipeline --dry-run")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    project_root = Path(__file__).resolve().parent
    database_path = args.database if args.database.is_absolute() else project_root / args.database
    if args.candidates:
        candidates_path = args.candidates if args.candidates.is_absolute() else project_root / args.candidates
        queue = convert_candidates(candidates_path, database_path)
        generated_queue_path = (
            project_root / "queues" / "production"
            / f"topic_queue_{queue['run_id'].removeprefix('TF_').lower()}.json"
        )
        write_queue_atomic(queue, generated_queue_path)
        print(f"[pipeline] converted candidates to {generated_queue_path}", flush=True)
    else:
        queue_path = args.queue if args.queue.is_absolute() else project_root / args.queue
        if queue_path.is_file():
            assigned_ids = prepare_queue_asset_ids(queue_path, project_root, database_path)
            if assigned_ids:
                print(
                    f"[pipeline] assigned {len(assigned_ids)} AST IDs "
                    f"{assigned_ids[0]} to {assigned_ids[-1]} and saved {queue_path}",
                    flush=True,
                )
        queue = load_topic_queue(queue_path)
    config = json.loads((project_root / "config/stock_icon_pipeline.json").read_text(encoding="utf-8"))
    print(
        f"[pipeline] queue={queue['run_id']} assets={len(queue['assets'])} "
        f"resume={args.resume} upload_draft={args.upload_draft} upload_draft_dry_run={args.upload_draft_dry_run}",
        flush=True,
    )
    if args.max_workers > 1:
        print("Stock Icon Pipeline V1 serializes registry writes; max-workers is currently capped at 1.", file=sys.stderr)

    image_model = args.image_model
    print(f"[pipeline] image_model={image_model}", flush=True)
    metadata_provider = (args.metadata_provider or legacy.get_default_metadata_provider(project_root)).lower()
    if args.metadata_model:
        metadata_model = legacy.resolve_metadata_model_alias(args.metadata_model)
    elif args.metadata_provider == "nim":
        metadata_model = NIM_METADATA_PRESET
    else:
        metadata_model = legacy.resolve_metadata_model_alias(legacy.get_default_metadata_model(project_root))

    gflow_client = None
    local_fallback_generate = None
    local_fallback_model = None
    gflow_model_key = image_model.rsplit("/", 1)[-1]
    if args.prefer_gflow and not args.dry_run and not args.skip_image_generation:
        if gflow_model_key in GFLOW_MODELS:
            pacing = GFlowPacing(
                upscale_min_seconds=args.gflow_upscale_min,
                upscale_max_seconds=args.gflow_upscale_max,
                pause_after_images=args.gflow_pause_every,
                profile_switch_min_minutes=args.gflow_profile_switch_min,
                profile_switch_max_minutes=args.gflow_profile_switch_max,
            )
            gflow_client = build_gflow_client(
                project_root,
                gflow_model_key,
                pacing=pacing,
                allow_fallback=not args.gflow_only,
                fallback_mode=args.gflow_fallback,
                profiles=args.gflow_profiles,
                browser_visibility=args.gflow_browser_visibility,
                browser_engine=args.gflow_browser_engine,
                transport=args.gflow_transport,
                reuse_project=not args.gflow_no_reuse_project,
                client_cls=GFlowImages,
            )
            if args.gflow_profiles:
                print(
                    f"[pipeline] gflow_profiles={','.join(args.gflow_profiles)} "
                    f"({len(args.gflow_profiles)} configured, random rotation)",
                    flush=True,
                )
            print(f"[pipeline] gflow_route_hint={describe_gflow_route_hint(gflow_model_key)}", flush=True)
            if gflow_model_key in GFLOW_RETIRING_MODELS:
                print(
                    f"[pipeline] warning: {gflow_model_key} (nano-pro) retires on {GFLOW_RETIRING_MODELS[gflow_model_key]}; "
                    "consider --image-model nano3 (Plan A) or --image-model nanobanana21",
                    flush=True,
                )
            if args.gflow_only or args.gflow_fallback == GFLOW_FALLBACK_PAUSE:
                mode_label = (
                    "gflow Plan A (nano3 2K -> auto nano2 2K on exit 47; pause on cooldown, no sleep)"
                    if gflow_model_key == GFLOW_NANO3_MODEL
                    else "gflow unified (pause cleanly on cooldown, no sleep)"
                )
            elif args.gflow_fallback == GFLOW_FALLBACK_LOCAL:
                local_fallback_model = LOCAL_IMAGE_MODELS[GFLOW_LOCAL_FALLBACK_QUANT]

                def local_fallback_generate(
                    *, asset_id, asset_dir, prompt, aspect_ratio, resolution, on_stage=None, on_line=None
                ):
                    return generate_local_image_bytes(
                        project_root=project_root,
                        work_dir=asset_dir,
                        prompt=prompt,
                        aspect_ratio=aspect_ratio,
                        resolution=resolution,
                        text_encoder=GFLOW_LOCAL_FALLBACK_ENCODER,
                        image_quant=GFLOW_LOCAL_FALLBACK_QUANT,
                        on_stage=on_stage,
                        on_line=on_line,
                    )

                mode_label = (
                    f"gflow first -> Local MiniMax H3 {GFLOW_LOCAL_FALLBACK_QUANT} "
                    f"(Encoder {GFLOW_LOCAL_FALLBACK_ENCODER}, {GFLOW_LOCAL_FALLBACK_RESOLUTION})"
                )
            else:
                mode_label = "gflow first -> Vertex fallback"
            print(f"[pipeline] image_source={mode_label}", flush=True)
        else:
            print(
                f"[pipeline] warning: model {image_model} is not supported by gflow; using Vertex AI API",
                flush=True,
            )

    generation_started = 0

    def reserve_image() -> bool:
        nonlocal generation_started
        if args.max_images is not None and generation_started >= args.max_images:
            return False
        generation_started += 1
        return True

    batch_id = args.batch_id or queue["run_id"].replace("TF_", "BATCH_", 1)
    command_id = f"{queue['run_id']}_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
    billing_config = config.get("billing") or {}
    official_cost_lookup = None
    if billing_config.get("export_table") and billing_config.get("project_id"):
        official_cost_lookup = BigQueryBillingReconciler(
            table_path=billing_config["export_table"],
            project_id=billing_config["project_id"],
        ).lookup
    usage_ledger = UsageLedger(
        usage_dir=project_root / "output" / "usage",
        command_id=command_id,
        progress=lambda message: print(message, flush=True),
        official_cost_lookup=official_cost_lookup,
    )
    try:
        with Registry(database_path) as registry:
            if not args.dry_run and not args.skip_image_generation:
                from stock_pipeline.queue_claims import QueueClaims
                if not QueueClaims(project_root, registry).acquire(queue):
                    print("Skipped: another device or run owns this queue.", flush=True)
                    return 0
            pipeline = StockPipeline(
                project_root=project_root, registry=registry,
                gflow=gflow_client,
                local_fallback_generate=local_fallback_generate,
                local_fallback_model=local_fallback_model,
                image_model=image_model, metadata_provider=metadata_provider,
                metadata_model=metadata_model,
                minimum_resolution=config["image"]["minimum_resolution"],
                progress=lambda message: print(message, flush=True),
                usage_recorder=usage_ledger.record,
                config=config,
            )
            summary = pipeline.run_queue(
                queue, resume=args.resume, force_image=args.force_image,
                force_metadata=args.force_metadata,
                skip_image_generation=args.skip_image_generation or args.dry_run,
                skip_metadata=args.skip_metadata or args.dry_run,
                skip_staging=args.skip_staging or args.dry_run,
                batch_id=batch_id,
                reserve_image=reserve_image if args.max_images is not None else None,
            )
            wants_upload_step = args.upload_draft or args.upload_draft_dry_run
            halted_for_error = gflow_client is not None and gflow_client.is_halted
            paused_for_cooldown = gflow_client is not None and gflow_client.is_paused
            if halted_for_error:
                print(
                    f"[pipeline] gflow halted batch immediately ({type(gflow_client.halted_error).__name__}); "
                    "remaining assets were not submitted.",
                    flush=True,
                )
            if paused_for_cooldown:
                print(f"[pipeline] {gflow_client.paused_message}", flush=True)
                if wants_upload_step:
                    print("[pipeline] Adobe upload skipped: gflow paused for cooldown; rerun after cooldown to finish.", flush=True)
            elif wants_upload_step and (summary["failed"] or halted_for_error):
                print("[pipeline] Adobe upload skipped: assets failed processing/QC. "
                      "Review per-asset qc.json and registry errors; saved originals are preserved.", flush=True)
            elif wants_upload_step:
                batch_dir = project_root / "output" / "adobe_batches" / batch_id
                validate_batch_ready_for_upload(registry, batch_dir)
                upload_started = time.perf_counter()
                upload_draft(
                    project_root, batch_dir, cdp=args.cdp,
                    user_data_dir=args.user_data_dir,
                    resume_after=args.upload_resume_after, dry_run=args.upload_draft_dry_run,
                )
            if args.upload_draft and not summary["failed"] and not paused_for_cooldown and not halted_for_error:
                uploaded_ids = mark_batch_uploaded_draft(registry, batch_dir)
                upload_duration = round(time.perf_counter() - upload_started, 3)
                for asset_id in uploaded_ids:
                    asset = registry.get_asset(asset_id)
                    AssetLogger(Path(asset["image_path"]).parent).event(
                        "adobe_upload", batch_id=batch_id,
                        duration_seconds=upload_duration,
                    )
                pipeline.refresh_manifests(uploaded_ids)
    finally:
        usage_ledger.finalize()

    print(f"Total: {summary['total']}")
    print(f"Succeeded: {summary['succeeded']}")
    print(f"Failed: {summary['failed']}")
    print(f"Ready to Upload: {summary['ready_to_upload']}")
    print(f"Needs Review: {summary['needs_review']}")
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
