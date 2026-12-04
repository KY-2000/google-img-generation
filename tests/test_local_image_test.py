import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

import stock_batch_manager
from stock_pipeline.batch_manager import new_run_dir
from stock_pipeline.local_image_test import (
    apply_local_memory_budgets,
    generate_local_image_bytes,
    is_local_oom_line,
    local_memory_budgets,
    preview_size,
    run_sd_cli,
)
from stock_pipeline.manager_baseline import TEST_QUEUE


class LocalImageTestTests(unittest.TestCase):
    def test_preview_dimensions_keep_exact_ratio(self):
        self.assertEqual(preview_size("16:9"), (2048, 1152))
        self.assertEqual(preview_size("9:16"), (1152, 2048))
        self.assertEqual(preview_size("1:1"), (2048, 2048))

    def test_reads_carriage_return_steps_and_stops_a_silent_process(self):
        with tempfile.TemporaryDirectory() as folder:
            stop = Event()
            lines = []

            def on_line(line):
                lines.append(line)
                stop.set()

            command = [sys.executable, "-c", 'import sys,time; sys.stdout.write(" |==>| 2/6 - 1.30s/it\\r"); '
                       'sys.stdout.flush(); time.sleep(60)']
            self.assertIsNone(run_sd_cli(command, Path(folder), stop.is_set, on_line))
            self.assertEqual(lines, [" |==>| 2/6 - 1.30s/it"])

    def test_local_worker_reuses_queue_prompts_and_isolates_output(self):
        project = Path(stock_batch_manager.__file__).parent
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copytree(project / "schemas", root / "schemas")
            shutil.copytree(project / "config/prompts", root / "config/prompts")
            source = json.loads((project / TEST_QUEUE).read_text(encoding="utf-8-sig"))
            source["assets"] = source["assets"][:2]
            for asset, ratio in zip(source["assets"], ("16:9", "9:16")):
                asset.update(aspect_ratio=ratio, prompt=f"Illustration for {ratio}", negative_prompt="No text")
            queue_path = root / TEST_QUEUE
            queue_path.parent.mkdir(parents=True)
            queue_path.write_text(json.dumps(source), encoding="utf-8")
            run_dir = new_run_dir(root)
            placeholder = root / "mock-model.gguf"
            placeholder.touch()
            settings = dict.fromkeys(("LOCAL_SD_CLI", "LOCAL_H3_DIT", "LOCAL_H3_TEXT_ENCODER", "LOCAL_H3_VAE"),
                                     str(placeholder))
            calls = []

            def generate(args, cwd, should_stop, on_line):
                self.assertEqual(args[args.index("--backend") + 1], "diffusion=cuda0,te=cpu,vae=cuda0")
                self.assertEqual(args[args.index("--max-vram") + 1], "5")
                self.assertIn("--mmap", args)
                self.assertIn("--sage-attn", args)
                self.assertEqual(args[args.index("--vae-tile-size") + 1], "1024x1024")
                width, height = (int(args[args.index(flag) + 1]) for flag in ("-W", "-H"))
                prompt = Path(args[args.index("--prompt-file") + 1]).read_text(encoding="utf-8")
                self.assertIn("Negative prompt:\nNo text", prompt)
                on_line(" |######| 6/6 - 1000.00MB/s\x1b[K")
                calls.append((width, height, prompt.splitlines()[0]))
                output = args[args.index("-o") + 1]
                script = ('import sys; from PIL import Image; '
                          'print(" |==>| 2/6 - 1s/it\\r |====>| 6/6 - 1s/it", flush=True); '
                          'Image.new("RGB", (int(sys.argv[1]), int(sys.argv[2]))).save(sys.argv[3])')
                return run_sd_cli([sys.executable, "-c", script, str(width), str(height), output], cwd,
                                  should_stop, on_line)

            output = io.StringIO()
            with (patch.object(stock_batch_manager, "ROOT", root), patch.dict("os.environ", settings),
                  patch("stock_pipeline.local_image_test.run_sd_cli", side_effect=generate),
                  patch("stock_batch_manager.git_sync") as git_sync,
                  patch("stock_pipeline.batch_manager.run_manager") as production, patch("sys.stdout", output)):
                code = stock_batch_manager.worker(run_dir, None, None, max_images=2, local_queue=queue_path)
            self.assertEqual(code, 0, output.getvalue())
            git_sync.assert_not_called()
            production.assert_not_called()
            self.assertEqual(calls, [(2048, 1152, "Illustration for 16:9"), (1152, 2048, "Illustration for 9:16")])
            self.assertEqual(len(list((run_dir / "local_images").glob("*.png"))), 2)
            from stock_pipeline.manager_gallery import saved_images

            previews = saved_images(root)
            self.assertEqual([(item.queue, item.lane, item.theme) for item in previews],
                             [(TEST_QUEUE, "Local", asset["theme"]) for asset in source["assets"]])
            self.assertFalse((root / "data").exists())
            self.assertFalse((root / "output/assets").exists())
            events = [json.loads(line) for line in output.getvalue().splitlines()]
            progress = [event["asset_progress"] for event in events if "asset_progress" in event]
            self.assertEqual([event["step"] for event in progress if event["stage"] == "local_sampling"], [2, 2])
            self.assertEqual([event["step"] for event in progress if event["stage"] == "local_complete"], [6, 6])

    def test_memory_budgets_auto_adjust_for_1_to_1_4k_and_honor_env_overrides(self):
        # 4K 16:9 / 9:16 and 2K previews keep the validated 5 GiB / default chunk budget.
        self.assertEqual(local_memory_budgets(4096, 2304), ("5", None))
        self.assertEqual(local_memory_budgets(2304, 4096), ("5", None))
        self.assertEqual(local_memory_budgets(2048, 2048), ("5", None))
        # 1:1 4K (4096x4096) and other >9.44 MP 4K ratios auto-adjust both budgets.
        self.assertEqual(local_memory_budgets(4096, 4096), ("6", "1"))
        self.assertEqual(local_memory_budgets(4096, 3072), ("6", "1"))
        # Optional .env overrides take precedence cleanly.
        self.assertEqual(
            local_memory_budgets(
                4096, 4096,
                settings={"LOCAL_HIGH_RES_MAX_VRAM": "6.5", "LOCAL_H3_HIGH_RES_ATTN_CHUNK_BUDGET": "0.5"},
            ),
            ("6.5", "0.5"),
        )
        self.assertEqual(
            local_memory_budgets(
                4096, 2304,
                settings={"LOCAL_MAX_VRAM": "5.5", "LOCAL_H3_ATTN_CHUNK_BUDGET": "1.0"},
            ),
            ("5.5", "1.0"),
        )

        base = ["sd-cli", "--max-vram", "5", "--model-args", "foo=1,minimax_h3_attn_chunk_budget=2"]
        updated = apply_local_memory_budgets(base, max_vram="6", attn_chunk_budget="1")
        self.assertEqual(base[base.index("--max-vram") + 1], "5")  # does not mutate input
        self.assertEqual(updated[updated.index("--max-vram") + 1], "6")
        self.assertEqual(updated[updated.index("--model-args") + 1], "foo=1,minimax_h3_attn_chunk_budget=1")

        self.assertTrue(is_local_oom_line("execution engine cannot make enough memory available on CUDA0"))
        self.assertTrue(is_local_oom_line("minimax_h3 segment 5/54 failed during weight preparation"))
        self.assertFalse(is_local_oom_line("generate_image 4096x4096"))

    def test_generate_local_image_bytes_adjusts_1_to_1_budgets_and_retries_once_on_cuda_memory(self):
        clean_env = {
            "LOCAL_MAX_VRAM": "",
            "LOCAL_HIGH_RES_MAX_VRAM": "",
            "LOCAL_H3_ATTN_CHUNK_BUDGET": "",
            "LOCAL_H3_HIGH_RES_ATTN_CHUNK_BUDGET": "",
        }
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", clean_env):
            root = Path(folder)
            sd_cli = root / "sd-cli.exe"
            sd_cli.touch()
            base_cmd = [str(sd_cli), "--max-vram", "5", "--mmap"]
            calls = []
            logs = []

            def runner(args, _cwd, _should_stop, on_line):
                calls.append(list(args))
                if len(calls) == 1:
                    on_line("[W] execution engine cannot make enough memory available on CUDA0: need 5809 MB")
                    on_line("[E] minimax_h3 segment 5/54 (minimax_h3.blocks.1) failed during weight preparation")
                    return 1
                on_line(" |====>| 6/6 - 1.00s/it")
                Path(args[args.index("-o") + 1]).write_bytes(b"PNGDATA")
                return 0

            data = generate_local_image_bytes(
                project_root=root,
                work_dir=root / "work",
                prompt="Seamless floral pattern",
                aspect_ratio="1:1",
                resolution="4K",
                command_builder=lambda *_args: (sd_cli, list(base_cmd)),
                runner=runner,
                on_line=logs.append,
            )
            self.assertEqual(data, b"PNGDATA")
            self.assertEqual(len(calls), 2)
            # First attempt auto-adjusts both budgets for 4096x4096.
            self.assertEqual(calls[0][calls[0].index("--max-vram") + 1], "6")
            self.assertEqual(calls[0][calls[0].index("--model-args") + 1], "minimax_h3_attn_chunk_budget=1")
            # Second attempt tightens attention chunk budget on CUDA memory failure.
            self.assertEqual(calls[1][calls[1].index("--max-vram") + 1], "6")
            self.assertEqual(calls[1][calls[1].index("--model-args") + 1], "minimax_h3_attn_chunk_budget=0.5")
            self.assertTrue(any("Auto-adjusted local memory budgets" in line for line in logs))
            self.assertTrue(any("retrying once with minimax_h3_attn_chunk_budget=0.5 GiB" in line for line in logs))

            # 16:9 4K keeps --max-vram 5 and omits --model-args.
            wide_calls = []

            def wide_runner(args, _cwd, _should_stop, on_line):
                wide_calls.append(list(args))
                Path(args[args.index("-o") + 1]).write_bytes(b"WIDE")
                return 0

            self.assertEqual(
                generate_local_image_bytes(
                    project_root=root,
                    work_dir=root / "work",
                    prompt="Wide banner",
                    aspect_ratio="16:9",
                    resolution="4K",
                    command_builder=lambda *_args: (sd_cli, list(base_cmd)),
                    runner=wide_runner,
                ),
                b"WIDE",
            )
            self.assertEqual(wide_calls[0][wide_calls[0].index("--max-vram") + 1], "5")
            self.assertNotIn("--model-args", wide_calls[0])

            # Persistent CUDA memory failure reports CUDA memory exhausted after one retry.
            oom_calls = []

            def always_oom(args, _cwd, _should_stop, on_line):
                oom_calls.append(list(args))
                on_line("[W] execution engine cannot make enough memory available on CUDA0")
                return 1

            with self.assertRaisesRegex(RuntimeError, "CUDA memory exhausted"):
                generate_local_image_bytes(
                    project_root=root,
                    work_dir=root / "work",
                    prompt="Still too tight",
                    aspect_ratio="1:1",
                    resolution="4K",
                    command_builder=lambda *_args: (sd_cli, list(base_cmd)),
                    runner=always_oom,
                )
            self.assertEqual(len(oom_calls), 2)

            # Non-OOM exit does not retry.
            non_oom_calls = []

            def generic_fail(args, _cwd, _should_stop, on_line):
                non_oom_calls.append(list(args))
                on_line("invalid prompt file")
                return 2

            with self.assertRaisesRegex(RuntimeError, "sd-cli exited with code 2"):
                generate_local_image_bytes(
                    project_root=root,
                    work_dir=root / "work",
                    prompt="Fail fast",
                    aspect_ratio="1:1",
                    resolution="4K",
                    command_builder=lambda *_args: (sd_cli, list(base_cmd)),
                    runner=generic_fail,
                )
            self.assertEqual(len(non_oom_calls), 1)
