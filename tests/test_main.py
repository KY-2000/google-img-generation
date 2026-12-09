import tempfile
import unittest
from unittest import mock
from pathlib import Path
import json
import shutil
import sys
from types import SimpleNamespace

import main


class FinalImageSelectionTests(unittest.TestCase):
    def test_skips_thought_images_before_final_image(self):
        response = SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[
            SimpleNamespace(thought=True, inline_data=SimpleNamespace(data=b"draft-1k")),
            SimpleNamespace(thought=None, inline_data=SimpleNamespace(data=b"final-4k")),
        ]))])
        self.assertEqual(list(main.iter_inline_images(response)), [b"final-4k"])

    def test_thought_only_response_does_not_return_a_draft(self):
        response = SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[
            SimpleNamespace(thought=True, inline_data=SimpleNamespace(data=b"draft")),
        ]))])
        self.assertEqual(list(main.iter_inline_images(response)), [])


class ApiUsageCallbackTests(unittest.TestCase):
    def test_nano_banana_3_uses_image_output_and_supported_thinking_levels(self):
        generate = mock.Mock(return_value=SimpleNamespace(candidates=[
            SimpleNamespace(content=SimpleNamespace(parts=[
                SimpleNamespace(inline_data=SimpleNamespace(data=b"final")),
            ])),
        ]))
        client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
        for level in (None, "MINIMAL", "MEDIUM", "HIGH"):
            with self.subTest(level=level):
                result = main.generate_image_bytes(
                    client, "scene", "gemini-nano-banana-3", 0.7, 0.8, "16:9", "2K",
                    thinking_level=level,
                )
                self.assertEqual(result, b"final")
                config = generate.call_args.kwargs["config"].model_dump(exclude_none=True, by_alias=True)
                expected = {
                    "imageConfig": {"aspectRatio": "16:9", "imageSize": "2K"},
                    "responseModalities": ["TEXT", "IMAGE"],
                }
                if level:
                    expected["thinkingConfig"] = {"thinkingLevel": level}
                self.assertEqual(config, expected)
        generate.reset_mock()
        with self.assertRaisesRegex(ValueError, "Thinking level LOW is unsupported"):
            main.generate_image_bytes(
                client, "scene", "gemini-nano-banana-3", 0.7, 0.8, "16:9", "2K", thinking_level="LOW",
            )
        generate.assert_not_called()

    def test_nano_banana_21_omits_unsupported_sampling_parameters(self):
        response = SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[
            SimpleNamespace(thought=True, inline_data=SimpleNamespace(data=b"draft")),
            SimpleNamespace(inline_data=SimpleNamespace(data=b"final")),
        ]))])
        for ratio, level in (("16:9", None), ("9:16", "MINIMAL"), ("16:9", "MEDIUM"), ("9:16", "HIGH")):
            with self.subTest(ratio=ratio, level=level):
                generate = mock.Mock(return_value=response)
                client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
                result = main.generate_image_bytes(client, "scene", "gemini-nano-banana-2.1",
                                                   0.7, 0.8, ratio, "4K", thinking_level=level)
                self.assertEqual(result, b"final")
                config = generate.call_args.kwargs["config"].model_dump(exclude_none=True, by_alias=True)
                expected = {"imageConfig": {"aspectRatio": ratio, "imageSize": "4K"}}
                if level:
                    expected["thinkingConfig"] = {"thinkingLevel": level}
                self.assertEqual(config, expected)

    def test_pro_image_keeps_sampling_parameters(self):
        response = SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[
            SimpleNamespace(inline_data=SimpleNamespace(data=b"final")),
        ]))])
        generate = mock.Mock(return_value=response)
        client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
        for level in (None, "HIGH"):
            with self.subTest(level=level):
                main.generate_image_bytes(client, "scene", "gemini-3-pro-image", 0.7, 0.8, "16:9", "4K",
                                          thinking_level=level)
                config = generate.call_args.kwargs["config"].model_dump(exclude_none=True, by_alias=True)
                self.assertEqual(config["temperature"], 0.7)
                self.assertEqual(config["topP"], 0.8)
                self.assertEqual(config.get("thinkingConfig"), {"thinkingLevel": level} if level else None)
        generate.reset_mock()
        with self.assertRaisesRegex(ValueError, "unsupported for gemini-3-pro-image"):
            main.generate_image_bytes(client, "scene", "gemini-3-pro-image", 0.7, 0.8, "16:9", "4K",
                                      thinking_level="MEDIUM")
        generate.assert_not_called()

    def _fake_google_types(self):
        return SimpleNamespace(
            GenerateContentConfig=lambda **kwargs: kwargs,
            ImageConfig=lambda **kwargs: kwargs,
            Part=SimpleNamespace(from_bytes=lambda **kwargs: kwargs),
        )

    def test_image_generation_reports_google_usage_metadata(self):
        usage_metadata = SimpleNamespace(
            prompt_token_count=123,
            candidates_token_count=2000,
            thoughts_token_count=0,
            cached_content_token_count=0,
            total_token_count=2123,
        )
        response = SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[SimpleNamespace(inline_data=SimpleNamespace(data=b"image"))]
                    )
                )
            ],
            usage_metadata=usage_metadata,
        )
        client = SimpleNamespace(
            models=SimpleNamespace(generate_content=lambda **kwargs: response)
        )
        reported = []
        fake_module = SimpleNamespace(types=self._fake_google_types())

        with mock.patch.dict(sys.modules, {"google.genai": fake_module}):
            result = main.generate_image_bytes(
                client,
                "prompt",
                "gemini-3-pro-image-preview",
                1.0,
                0.95,
                "1:1",
                "4K",
                usage_callback=reported.append,
            )

        self.assertEqual(result, b"image")
        self.assertEqual(reported[0]["prompt_tokens"], 123)
        self.assertEqual(reported[0]["output_tokens"], 2000)

    def test_google_metadata_reports_usage_metadata(self):
        usage_metadata = SimpleNamespace(
            prompt_token_count=456,
            candidates_token_count=78,
            thoughts_token_count=9,
            cached_content_token_count=0,
            total_token_count=543,
        )
        response = SimpleNamespace(text='{"title":"example"}', usage_metadata=usage_metadata)
        generate_content = mock.Mock(return_value=response)
        client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )
        reported = []
        fake_module = SimpleNamespace(types=self._fake_google_types())

        with tempfile.TemporaryDirectory() as tmpdir:
            image_path = Path(tmpdir) / "image.png"
            image_path.write_bytes(b"png")
            with mock.patch.dict(sys.modules, {"google.genai": fake_module}):
                result = main.generate_google_metadata_text(
                    client,
                    image_path,
                    "user",
                    "system",
                    "gemini-2.5-flash",
                    0.2,
                    0.9,
                    usage_callback=reported.append,
                )

        self.assertEqual(result, '{"title":"example"}')
        self.assertEqual(generate_content.call_args.kwargs["config"]["http_options"], {"timeout": 180000})
        self.assertEqual(reported[0]["prompt_tokens"], 456)
        self.assertEqual(reported[0]["thoughts_tokens"], 9)


class EnvLoadingTests(unittest.TestCase):
    def test_load_env_file_reads_google_cloud_project(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            env_path = Path(tmpdir) / ".env"
            env_path.write_text(
                "GOOGLE_CLOUD_PROJECT=test-project\nOTHER_VALUE=ignored\n",
                encoding="utf-8",
            )

            env_vars = main.load_env_file(env_path)

            self.assertEqual(env_vars["GOOGLE_CLOUD_PROJECT"], "test-project")

    def test_get_vertex_ai_config_reads_project_and_location_from_env_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            env_path = project_root / ".env"
            env_path.write_text(
                "GOOGLE_CLOUD_PROJECT=test-project\nGOOGLE_CLOUD_LOCATION=us-central1\n",
                encoding="utf-8",
            )

            config = main.get_vertex_ai_config(project_root)

            self.assertEqual(
                config,
                {
                    "project": "test-project",
                    "location": "us-central1",
                },
            )

    def test_get_google_auth_mode_reads_env_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            env_path = project_root / ".env"
            env_path.write_text(
                "GOOGLE_AUTH_MODE=api_key\n",
                encoding="utf-8",
            )

            auth_mode = main.get_google_auth_mode(project_root)

            self.assertEqual(auth_mode, "api_key")

    def test_get_google_api_key_reads_env_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            env_path = project_root / ".env"
            env_path.write_text(
                "VERTEX_API_KEY=test-vertex-key\n",
                encoding="utf-8",
            )

            api_key = main.get_google_api_key(project_root)

            self.assertEqual(api_key, "test-vertex-key")

    def test_get_default_image_model_reads_image_model_from_env_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            env_path = project_root / ".env"
            env_path.write_text(
                "IMAGE_MODEL=nanobanana2\n",
                encoding="utf-8",
            )

            model = main.get_default_image_model(project_root)

            self.assertEqual(model, "gemini-3.1-flash-image-preview")

    def test_get_default_metadata_provider_reads_env_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            env_path = project_root / ".env"
            env_path.write_text(
                "METADATA_PROVIDER=openrouter\n",
                encoding="utf-8",
            )

            provider = main.get_default_metadata_provider(project_root)

            self.assertEqual(provider, "openrouter")

    def test_get_default_metadata_model_reads_env_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            env_path = project_root / ".env"
            env_path.write_text(
                "METADATA_MODEL=qwenfree\n",
                encoding="utf-8",
            )

            model = main.get_default_metadata_model(project_root)

            self.assertEqual(model, "qwen/qwen3.6-plus:free")

    def test_get_nim_api_key_reads_env_file(self):
        project_root = Path.cwd()
        temp_root = project_root / "output" / "test-env-nim-key"
        shutil.rmtree(temp_root, ignore_errors=True)
        temp_root.mkdir(parents=True)
        env_path = temp_root / ".env"
        env_path.write_text(
            "NIM_API_KEY=test-nim-key\n",
            encoding="utf-8",
        )

        try:
            api_key = main.get_nim_api_key(temp_root)
            self.assertEqual(api_key, "test-nim-key")
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)


class ModelAliasTests(unittest.TestCase):
    def test_resolve_image_model_alias_maps_nanobanana2(self):
        self.assertEqual(
            main.resolve_image_model_alias("nanobanana2"),
            "gemini-3.1-flash-image-preview",
        )

    def test_resolve_image_model_alias_maps_nanobananapro(self):
        self.assertEqual(
            main.resolve_image_model_alias("nanobananapro"),
            "gemini-3-pro-image-preview",
        )

    def test_resolve_image_model_alias_keeps_full_model_name(self):
        self.assertEqual(
            main.resolve_image_model_alias("gemini-3-pro-image-preview"),
            "gemini-3-pro-image-preview",
        )

    def test_resolve_metadata_model_alias_maps_qwenfree(self):
        self.assertEqual(
            main.resolve_metadata_model_alias("qwenfree"),
            "qwen/qwen3.6-plus:free",
        )

    def test_resolve_metadata_model_alias_maps_minimaxfree(self):
        self.assertEqual(
            main.resolve_metadata_model_alias("minimaxfree"),
            "minimax/minimax-m2.5:free",
        )

    def test_resolve_metadata_model_alias_maps_nemotronsuperfree(self):
        self.assertEqual(
            main.resolve_metadata_model_alias("nemotronsuperfree"),
            "nvidia/nemotron-3-super-120b-a12b:free",
        )

    def test_resolve_metadata_model_alias_maps_kimik25(self):
        self.assertEqual(
            main.resolve_metadata_model_alias("kimik25"),
            "moonshotai/kimi-k2.5",
        )


class OutputLayoutTests(unittest.TestCase):
    def test_create_run_output_dir_creates_timestamped_subdir_in_output(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)

            run_dir = main.create_run_output_dir(project_root, timestamp="20260403-120000")

            self.assertEqual(run_dir, project_root / "output" / "20260403-120000")
            self.assertTrue(run_dir.is_dir())

    def test_save_prompt_writes_prompt_txt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = Path(tmpdir)

            prompt_path = main.save_prompt(run_dir, "hello world")

            self.assertEqual(prompt_path.name, "prompt.txt")
            self.assertEqual(prompt_path.read_text(encoding="utf-8"), "hello world")

    def test_save_run_config_writes_generation_parameters_json(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = Path(tmpdir)

            config_path = main.save_run_config(
                run_dir=run_dir,
                config={
                    "model": "gemini-3-pro-image-preview",
                    "metadata_model": "gemini-2.5-flash",
                    "temperature": 0.9,
                    "top_p": 0.8,
                    "count": 3,
                    "aspect_ratio": "16:9",
                    "resolution": "2K",
                },
            )

            self.assertEqual(
                config_path.read_text(encoding="utf-8"),
                '{\n  "aspect_ratio": "16:9",\n  "count": 3,\n  "metadata_model": "gemini-2.5-flash",\n  "model": "gemini-3-pro-image-preview",\n  "resolution": "2K",\n  "temperature": 0.9,\n  "top_p": 0.8\n}',
            )

    def test_create_temp_png_path_returns_closed_writable_path(self):
        temp_path = main.create_temp_png_path()

        try:
            self.assertEqual(temp_path.suffix, ".png")
            self.assertFalse(temp_path.exists())
            temp_path.write_bytes(b"test")
            self.assertEqual(temp_path.read_bytes(), b"test")
        finally:
            temp_path.unlink(missing_ok=True)

    def test_find_missing_background_removals_returns_only_unprocessed_images(self):
        output_root = Path.cwd() / "output" / "test-rembg-scan"
        shutil.rmtree(output_root, ignore_errors=True)
        run_dir = output_root / "20260407-153000"
        run_dir.mkdir(parents=True)

        try:
            (run_dir / "img-1.png").write_bytes(b"one")
            (run_dir / "img-2.png").write_bytes(b"two")
            (run_dir / "img-rembg-20260407-153000-1.png").write_bytes(b"done")
            (run_dir / "notes.txt").write_text("ignore", encoding="utf-8")

            pending = main.find_missing_background_removals(output_root)

            self.assertEqual(
                pending,
                [
                    (
                        run_dir / "img-2.png",
                        run_dir / "img-rembg-20260407-153000-2.png",
                    )
                ],
            )
        finally:
            shutil.rmtree(output_root, ignore_errors=True)

    def test_list_original_images_in_run_dir_ignores_rembg_files(self):
        run_dir = Path.cwd() / "output" / "test-compare-run" / "20260413-120000"
        shutil.rmtree(run_dir.parent, ignore_errors=True)
        run_dir.mkdir(parents=True)

        try:
            (run_dir / "img-1.png").write_bytes(b"one")
            (run_dir / "img-2.png").write_bytes(b"two")
            (run_dir / "img-rembg-20260413-120000-1.png").write_bytes(b"done")
            (run_dir / "prompt.txt").write_text("prompt", encoding="utf-8")

            originals = main.list_original_images_in_run_dir(run_dir)

            self.assertEqual(
                originals,
                [
                    run_dir / "img-1.png",
                    run_dir / "img-2.png",
                ],
            )
        finally:
            shutil.rmtree(run_dir.parent, ignore_errors=True)


class ComparisonHelperTests(unittest.TestCase):
    def test_parse_model_spec_splits_provider_and_model(self):
        self.assertEqual(
            main.parse_model_spec("google:gemini-2.5-flash"),
            ("google", "gemini-2.5-flash"),
        )


class MetadataPromptTests(unittest.TestCase):
    def test_build_metadata_user_prompt_embeds_generation_prompt_and_categories(self):
        user_prompt = main.build_metadata_user_prompt(
            generation_prompt="sunlit oranges on a white table",
            category_list="1. Animals\n7. Food",
        )

        self.assertIn("Analyze this image for Adobe Stock metadata.", user_prompt)
        self.assertIn("sunlit oranges on a white table", user_prompt)
        self.assertIn("1. Animals\n7. Food", user_prompt)

    def test_build_openrouter_metadata_payload_includes_text_and_image(self):
        payload = main.build_openrouter_metadata_payload(
            model="qwen/qwen3.6-plus:free",
            system_prompt="system",
            user_prompt="user",
            image_data_url="data:image/png;base64,abc",
            temperature=0.7,
            top_p=0.85,
        )

        self.assertEqual(payload["model"], "qwen/qwen3.6-plus:free")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertEqual(payload["messages"][1]["content"][0]["type"], "text")
        self.assertEqual(payload["messages"][1]["content"][1]["type"], "image_url")
        self.assertEqual(
            payload["messages"][1]["content"][1]["image_url"]["url"],
            "data:image/png;base64,abc",
        )

    def test_build_nim_metadata_payload_includes_text_and_image(self):
        payload = main.build_nim_metadata_payload(
            model="moonshotai/kimi-k2.5",
            system_prompt="system",
            user_prompt="user",
            image_data_url="data:image/png;base64,abc",
            temperature=0.7,
            top_p=0.85,
        )

        self.assertEqual(payload["model"], "moonshotai/kimi-k2.5")
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertEqual(payload["messages"][1]["content"][0]["type"], "text")
        self.assertEqual(payload["messages"][1]["content"][1]["type"], "image_url")

    def test_nemotron_sends_aspect_preserving_preview_and_disables_thinking(self):
        import base64
        import io
        from PIL import Image

        with tempfile.TemporaryDirectory() as directory:
            image_path = Path(directory) / "original.png"
            Image.new("RGB", (4096, 2304), "red").save(image_path)
            response = mock.MagicMock()
            response.__enter__.return_value.read.return_value = b'{"choices":[{"message":{"content":"{}"}}]}'
            with mock.patch("main.urllib.request.urlopen", return_value=response) as call:
                result = main.generate_nim_metadata_text(
                    main.build_nim_metadata_client("test"), image_path, "user", "system",
                    main.NEMOTRON_VL_MODEL, 0.2, 0.9,
                )
            self.assertEqual(result, "{}")
            self.assertEqual(call.call_args.kwargs["timeout"], 180)
            payload = json.loads(call.call_args.args[0].data)
            self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})
            uri = payload["messages"][1]["content"][1]["image_url"]["url"]
            self.assertTrue(uri.startswith("data:image/jpeg;base64,"))
            data = base64.b64decode(uri.split(",", 1)[1])
            self.assertLessEqual(len(data), 130_000)
            with Image.open(io.BytesIO(data)) as preview:
                self.assertEqual(preview.size, (1024, 576))
            with Image.open(image_path) as original:
                self.assertEqual(original.size, (4096, 2304))

    def test_stock_nim_requests_use_the_platform_schema_and_report_finish_reason(self):
        from PIL import Image
        from stock_pipeline.metadata_generator import NIM_METADATA_MODELS, generate_metadata_for_asset

        expected_fields = {
            "Adobe Stock": {"title", "keywords", "category_code", "category_name", "qc"},
            "Dreamstime": {"title", "description", "keywords", "subject_category_codes"},
        }
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "original.png"
            Image.new("RGB", (64, 64)).save(image)
            for platform, fields in expected_fields.items():
                for model in NIM_METADATA_MODELS:
                    with self.subTest(platform=platform, model=model):
                        progress = mock.Mock()
                        response = mock.MagicMock()
                        response.__enter__.return_value.read.return_value = json.dumps({
                            "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                        }).encode()
                        with mock.patch("main.urllib.request.urlopen", return_value=response) as call:
                            generate_metadata_for_asset(
                                client=main.build_nim_metadata_client("test"), provider="nim", image_path=image,
                                theme="test", generation_prompt="test", category_list="test", system_prompt="test",
                                model=model, platform=platform, response_progress=progress,
                            )
                        payload = json.loads(call.call_args.args[0].data)
                        expected_limit = {
                            "mistralai/mistral-large-4-1t-a52b": 4096 if platform == "Dreamstime" else 8192,
                            "stepfun-ai/step-5-preview": 8192,
                            "nvidia/nemotron-3.5-super-vl-120b-a12b": 2048,
                        }[model]
                        self.assertEqual(payload["max_tokens"], expected_limit)
                        expected_timeout = 480 if (platform, model) == (
                            "Adobe Stock", "mistralai/mistral-large-4-1t-a52b",
                        ) else 180
                        self.assertEqual(call.call_args.kwargs["timeout"], expected_timeout)
                        response_format = payload["response_format"]
                        self.assertEqual(response_format["type"], "json_schema")
                        self.assertTrue(response_format["json_schema"]["strict"])
                        schema = response_format["json_schema"]["schema"]
                        self.assertEqual(set(schema["properties"]), fields)
                        self.assertEqual(set(schema["required"]), fields)
                        self.assertFalse(schema["additionalProperties"])
                        progress.assert_called_once_with(f"NIM metadata response model={model} finish_reason=stop")


class MetadataParsingTests(unittest.TestCase):
    def test_parse_metadata_response_extracts_upload_fields(self):
        response_text = (
            "Title: Tropical fruit arrangement on white background\n"
            "Keywords: tropical fruit, fruit, fresh\n"
            "Category Code: 7\n"
            "Category Name: Food\n"
        )

        metadata = main.parse_metadata_response(response_text)

        self.assertEqual(metadata["Title"], "Tropical fruit arrangement on white background")
        self.assertEqual(metadata["Keywords"], "tropical fruit, fruit, fresh")
        self.assertEqual(metadata["Category"], "7")

    def test_parse_metadata_response_rejects_missing_required_field(self):
        with self.assertRaisesRegex(RuntimeError, "Category Name"):
            main.parse_metadata_response(
                "Title: Example only\n"
                "Keywords: keyword one, keyword two\n"
                "Category Code: 3\n"
            )


class MetadataOutputTests(unittest.TestCase):
    def test_save_metadata_outputs_writes_text_and_csv_files(self):
        response_text = (
            "Title: Young woman recording vlog in home studio\n"
            "Keywords: camera, content creator, recording\n"
            "Category Code: 13\n"
            "Category Name: People\n"
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = Path(tmpdir)

            metadata_txt_path, metadata_csv_path = main.save_metadata_outputs(
                run_dir=run_dir,
                rows=[
                    {
                        "image_filename": "img-rembg-20260403-120000.png",
                        "response_text": response_text,
                    }
                ],
            )

            self.assertEqual(
                metadata_txt_path.read_text(encoding="utf-8"),
                response_text.strip(),
            )
            csv_lines = metadata_csv_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(csv_lines[0], "Filename,Title,Keywords,Category,Releases")
            self.assertIn("img-rembg-20260403-120000.png", csv_lines[1])
            self.assertIn("Young woman recording vlog in home studio", csv_lines[1])
            self.assertIn(",13,", csv_lines[1])

    def test_save_metadata_outputs_writes_multiple_rows(self):
        response_text = (
            "Title: Young woman recording vlog in home studio\n"
            "Keywords: camera, content creator, recording\n"
            "Category Code: 13\n"
            "Category Name: People\n"
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            run_dir = Path(tmpdir)

            main.save_metadata_outputs(
                run_dir=run_dir,
                rows=[
                    {
                        "image_filename": "img-rembg-20260403-120000-1.png",
                        "response_text": response_text,
                    },
                    {
                        "image_filename": "img-rembg-20260403-120000-2.png",
                        "response_text": response_text,
                    },
                ],
            )

            csv_lines = (run_dir / "adobe_stock_metadata.csv").read_text(
                encoding="utf-8"
            ).splitlines()
            self.assertEqual(len(csv_lines), 3)
            self.assertIn("img-rembg-20260403-120000-1.png", csv_lines[1])
            self.assertIn("img-rembg-20260403-120000-2.png", csv_lines[2])


class ArgParsingTests(unittest.TestCase):
    def test_default_image_generation_model_is_gemini_3_pro_image_preview(self):
        args = main.parse_args(["example prompt"], project_root=Path("/tmp/project"))

        self.assertEqual(args.model, "gemini-3-pro-image-preview")

    def test_parse_args_accepts_generation_parameters(self):
        args = main.parse_args(
            [
                "example prompt",
                "--metadata-provider",
                "nim",
                "--metadata-model",
                "kimik25",
                "--temperature",
                "0.7",
                "--top-p",
                "0.85",
                "--count",
                "4",
                "--aspect-ratio",
                "16:9",
                "--resolution",
                "2K",
            ],
            project_root=Path("/tmp/project"),
        )

        self.assertEqual(args.metadata_provider, "nim")
        self.assertEqual(args.metadata_model, "moonshotai/kimi-k2.5")
        self.assertEqual(args.temperature, 0.7)
        self.assertEqual(args.top_p, 0.85)
        self.assertEqual(args.count, 4)
        self.assertEqual(args.aspect_ratio, "16:9")
        self.assertEqual(args.resolution, "2K")

    def test_parse_args_resolves_model_alias(self):
        args = main.parse_args(
            ["example prompt", "--model", "nanobananapro"],
            project_root=Path("/tmp/project"),
        )

        self.assertEqual(args.model, "gemini-3-pro-image-preview")

    def test_parse_args_resolves_metadata_model_alias(self):
        args = main.parse_args(
            [
                "example prompt",
                "--metadata-model",
                "nemotronsuperfree",
            ],
            project_root=Path("/tmp/project"),
        )

        self.assertEqual(args.metadata_model, "nvidia/nemotron-3-super-120b-a12b:free")


class RunFlowTests(unittest.TestCase):
    @mock.patch("main.save_metadata_outputs")
    @mock.patch("main.generate_metadata_text")
    @mock.patch("main.remove_background_ffmpeg")
    @mock.patch("main.save_png_from_bytes")
    @mock.patch("main.generate_image_bytes")
    @mock.patch("main.save_run_config")
    @mock.patch("main.save_prompt")
    @mock.patch("main.create_run_output_dir")
    @mock.patch("main.load_text_asset")
    @mock.patch("main.build_nim_metadata_client")
    @mock.patch("main.build_google_client")
    @mock.patch("main.get_nim_api_key")
    @mock.patch("main.get_google_auth_mode")
    @mock.patch("main.get_vertex_ai_config")
    def test_run_uses_nim_client_for_metadata_when_selected(
        self,
        mock_get_vertex_config,
        mock_get_google_auth_mode,
        mock_get_nim_key,
        mock_build_google_client,
        mock_build_nim_client,
        mock_load_text_asset,
        mock_create_run_output_dir,
        mock_save_prompt,
        mock_save_run_config,
        mock_generate_image_bytes,
        mock_save_png_from_bytes,
        mock_remove_background_ffmpeg,
        mock_generate_metadata_text,
        mock_save_metadata_outputs,
    ):
        project_root = Path.cwd()
        run_dir = project_root / "output" / "20260403-120000-nim"
        shutil.rmtree(run_dir, ignore_errors=True)
        run_dir.mkdir(parents=True)
        mock_create_run_output_dir.return_value = run_dir
        mock_get_google_auth_mode.return_value = "adc"
        mock_get_vertex_config.return_value = {
            "project": "test-project",
            "location": "global",
        }
        mock_get_nim_key.return_value = "test-nim-key"
        mock_load_text_asset.side_effect = ["system prompt", "1. Animals\n7. Food"]
        mock_generate_image_bytes.return_value = b"fake-image"
        mock_generate_metadata_text.return_value = (
            "Title: Example\n"
            "Keywords: one, two\n"
            "Category Code: 7\n"
            "Category Name: Food"
        )
        nim_client = object()
        mock_build_nim_client.return_value = nim_client

        try:
            main.run(
                prompt="example prompt",
                model="gemini-3-pro-image-preview",
                metadata_provider="nim",
                metadata_model="moonshotai/kimi-k2.5",
                project_root=project_root,
                temperature=0.7,
                top_p=0.85,
                count=1,
                aspect_ratio="16:9",
                resolution="2K",
            )

            mock_get_nim_key.assert_called_once_with(project_root)
            mock_build_nim_client.assert_called_once()
            self.assertEqual(
                mock_generate_metadata_text.call_args.kwargs["provider"],
                "nim",
            )
            self.assertIs(
                mock_generate_metadata_text.call_args.kwargs["client"],
                nim_client,
            )
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    @mock.patch("main.time.sleep")
    @mock.patch("main.save_metadata_outputs")
    @mock.patch("main.generate_metadata_text")
    @mock.patch("main.remove_background_ffmpeg")
    @mock.patch("main.save_png_from_bytes")
    @mock.patch("main.generate_image_bytes")
    @mock.patch("main.save_run_config")
    @mock.patch("main.save_prompt")
    @mock.patch("main.create_run_output_dir")
    @mock.patch("main.load_text_asset")
    @mock.patch("main.build_google_client")
    @mock.patch("main.get_google_auth_mode")
    @mock.patch("main.get_vertex_ai_config")
    def test_run_writes_text_and_json_session_logs(
        self,
        mock_get_vertex_config,
        mock_get_google_auth_mode,
        mock_build_google_client,
        mock_load_text_asset,
        mock_create_run_output_dir,
        mock_save_prompt,
        mock_save_run_config,
        mock_generate_image_bytes,
        mock_save_png_from_bytes,
        mock_remove_background_ffmpeg,
        mock_generate_metadata_text,
        mock_save_metadata_outputs,
        mock_sleep,
    ):
        project_root = Path.cwd()
        run_dir = project_root / "output" / "test-session-log"
        shutil.rmtree(run_dir, ignore_errors=True)
        run_dir.mkdir(parents=True)
        mock_create_run_output_dir.return_value = run_dir
        mock_get_google_auth_mode.return_value = "adc"
        mock_get_vertex_config.return_value = {
            "project": "test-project",
            "location": "global",
        }
        mock_load_text_asset.side_effect = ["system prompt", "1. Animals\n7. Food"]
        mock_generate_image_bytes.return_value = b"fake-image"
        mock_generate_metadata_text.return_value = (
            "Title: Example\n"
            "Keywords: one, two\n"
            "Category Code: 7\n"
            "Category Name: Food"
        )

        try:
            main.run(
                prompt="example prompt",
                model="gemini-3-pro-image-preview",
                metadata_model="gemini-2.5-flash",
                project_root=project_root,
                temperature=0.7,
                top_p=0.85,
                count=1,
                aspect_ratio="16:9",
                resolution="2K",
            )

            text_log = (run_dir / "session_log.txt").read_text(encoding="utf-8")
            json_log = json.loads((run_dir / "session_log.json").read_text(encoding="utf-8"))

            self.assertIn("Run started", text_log)
            self.assertIn("Session 1 completed", text_log)
            self.assertEqual(json_log["status"], "success")
            self.assertEqual(len(json_log["sessions"]), 1)
            self.assertEqual(json_log["sessions"][0]["status"], "success")
            self.assertIn("image_generation", json_log["sessions"][0]["steps"])
            self.assertIn("background_removal", json_log["sessions"][0]["steps"])
            self.assertIn("metadata_generation", json_log["sessions"][0]["steps"])
            mock_sleep.assert_not_called()
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    @mock.patch("main.time.sleep")
    @mock.patch("main.save_metadata_outputs")
    @mock.patch("main.generate_metadata_text")
    @mock.patch("main.remove_background_ffmpeg")
    @mock.patch("main.save_png_from_bytes")
    @mock.patch("main.generate_image_bytes")
    @mock.patch("main.save_run_config")
    @mock.patch("main.save_prompt")
    @mock.patch("main.create_run_output_dir")
    @mock.patch("main.load_text_asset")
    @mock.patch("main.build_google_client")
    @mock.patch("main.get_google_auth_mode")
    @mock.patch("main.get_vertex_ai_config")
    def test_run_retries_retryable_image_generation_errors_and_logs_wait_time(
        self,
        mock_get_vertex_config,
        mock_get_google_auth_mode,
        mock_build_google_client,
        mock_load_text_asset,
        mock_create_run_output_dir,
        mock_save_prompt,
        mock_save_run_config,
        mock_generate_image_bytes,
        mock_save_png_from_bytes,
        mock_remove_background_ffmpeg,
        mock_generate_metadata_text,
        mock_save_metadata_outputs,
        mock_sleep,
    ):
        class RetryableError(Exception):
            pass

        project_root = Path.cwd()
        run_dir = project_root / "output" / "test-session-log-retry"
        shutil.rmtree(run_dir, ignore_errors=True)
        run_dir.mkdir(parents=True)
        mock_create_run_output_dir.return_value = run_dir
        mock_get_google_auth_mode.return_value = "adc"
        mock_get_vertex_config.return_value = {
            "project": "test-project",
            "location": "global",
        }
        mock_load_text_asset.side_effect = ["system prompt", "1. Animals\n7. Food"]
        mock_generate_image_bytes.side_effect = [
            RetryableError("429 RESOURCE_EXHAUSTED"),
            b"fake-image",
        ]
        mock_generate_metadata_text.return_value = (
            "Title: Example\n"
            "Keywords: one, two\n"
            "Category Code: 7\n"
            "Category Name: Food"
        )

        try:
            main.run(
                prompt="example prompt",
                model="gemini-3-pro-image-preview",
                metadata_model="gemini-2.5-flash",
                project_root=project_root,
                temperature=0.7,
                top_p=0.85,
                count=1,
                aspect_ratio="16:9",
                resolution="2K",
            )

            json_log = json.loads((run_dir / "session_log.json").read_text(encoding="utf-8"))
            image_attempts = json_log["sessions"][0]["steps"]["image_generation"]["attempts"]

            self.assertEqual(mock_generate_image_bytes.call_count, 2)
            mock_sleep.assert_called_once_with(1.0)
            self.assertEqual(image_attempts[0]["status"], "error")
            self.assertEqual(image_attempts[0]["retry_wait_seconds"], 1.0)
            self.assertEqual(image_attempts[1]["status"], "success")
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    @mock.patch("main.save_metadata_outputs")
    @mock.patch("main.generate_metadata_text")
    @mock.patch("main.remove_background_ffmpeg")
    @mock.patch("main.save_png_from_bytes")
    @mock.patch("main.generate_image_bytes")
    @mock.patch("main.save_run_config")
    @mock.patch("main.save_prompt")
    @mock.patch("main.create_run_output_dir")
    @mock.patch("main.load_text_asset")
    @mock.patch("main.build_google_client")
    @mock.patch("main.get_google_auth_mode")
    @mock.patch("main.get_vertex_ai_config")
    def test_run_generates_multiple_images_sequentially(
        self,
        mock_get_vertex_config,
        mock_get_google_auth_mode,
        mock_build_google_client,
        mock_load_text_asset,
        mock_create_run_output_dir,
        mock_save_prompt,
        mock_save_run_config,
        mock_generate_image_bytes,
        mock_save_png_from_bytes,
        mock_remove_background_ffmpeg,
        mock_generate_metadata_text,
        mock_save_metadata_outputs,
    ):
        project_root = Path.cwd()
        run_dir = project_root / "output" / "20260403-120000"
        shutil.rmtree(run_dir, ignore_errors=True)
        run_dir.mkdir(parents=True)
        mock_create_run_output_dir.return_value = run_dir
        mock_get_google_auth_mode.return_value = "adc"
        mock_get_vertex_config.return_value = {
            "project": "test-project",
            "location": "global",
        }
        mock_load_text_asset.side_effect = ["system prompt", "1. Animals\n7. Food"]
        mock_generate_image_bytes.return_value = b"fake-image"
        mock_generate_metadata_text.return_value = (
            "Title: Example\n"
            "Keywords: one, two\n"
            "Category Code: 7\n"
            "Category Name: Food"
        )

        try:
            main.run(
                prompt="example prompt",
                model="gemini-3-pro-image-preview",
                metadata_model="gemini-2.5-flash",
                project_root=project_root,
                temperature=0.7,
                top_p=0.85,
                count=2,
                aspect_ratio="16:9",
                resolution="2K",
            )

            self.assertEqual(mock_generate_image_bytes.call_count, 2)
            self.assertEqual(mock_generate_metadata_text.call_count, 2)
            self.assertEqual(mock_generate_image_bytes.call_args_list[0].args[3], 0.7)
            self.assertEqual(mock_generate_image_bytes.call_args_list[0].args[4], 0.85)
            self.assertEqual(mock_generate_image_bytes.call_args_list[0].args[5], "16:9")
            self.assertEqual(mock_generate_image_bytes.call_args_list[0].args[6], "2K")
            self.assertEqual(mock_save_png_from_bytes.call_args_list[0].args[1], run_dir / "img-1.png")
            self.assertEqual(
                mock_remove_background_ffmpeg.call_args_list[1].args[1],
                run_dir / "img-rembg-20260403-120000-2.png",
            )
            mock_save_metadata_outputs.assert_called_once()
            rows = mock_save_metadata_outputs.call_args.kwargs["rows"]
            self.assertEqual(rows[0]["image_filename"], "img-rembg-20260403-120000-1.png")
            self.assertEqual(rows[1]["image_filename"], "img-rembg-20260403-120000-2.png")
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    @mock.patch("main.save_metadata_outputs")
    @mock.patch("main.generate_metadata_text")
    @mock.patch("main.remove_background_ffmpeg")
    @mock.patch("main.save_png_from_bytes")
    @mock.patch("main.generate_image_bytes")
    @mock.patch("main.save_run_config")
    @mock.patch("main.save_prompt")
    @mock.patch("main.create_run_output_dir")
    @mock.patch("main.load_text_asset")
    @mock.patch("main.build_google_client")
    @mock.patch("main.get_google_auth_mode")
    @mock.patch("main.get_vertex_ai_config")
    def test_run_can_skip_background_removal_and_use_original_image_filenames(
        self,
        mock_get_vertex_config,
        mock_get_google_auth_mode,
        mock_build_google_client,
        mock_load_text_asset,
        mock_create_run_output_dir,
        mock_save_prompt,
        mock_save_run_config,
        mock_generate_image_bytes,
        mock_save_png_from_bytes,
        mock_remove_background_ffmpeg,
        mock_generate_metadata_text,
        mock_save_metadata_outputs,
    ):
        project_root = Path.cwd()
        run_dir = project_root / "output" / "20260403-no-rembg"
        shutil.rmtree(run_dir, ignore_errors=True)
        run_dir.mkdir(parents=True)
        mock_create_run_output_dir.return_value = run_dir
        mock_get_google_auth_mode.return_value = "adc"
        mock_get_vertex_config.return_value = {
            "project": "test-project",
            "location": "global",
        }
        mock_load_text_asset.side_effect = ["system prompt", "1. Animals\n7. Food"]
        mock_generate_image_bytes.return_value = b"fake-image"
        mock_generate_metadata_text.return_value = (
            "Title: Example\n"
            "Keywords: one, two\n"
            "Category Code: 7\n"
            "Category Name: Food"
        )

        try:
            main.run(
                prompt="example prompt",
                model="gemini-3-pro-image-preview",
                metadata_model="gemini-2.5-flash",
                project_root=project_root,
                temperature=0.7,
                top_p=0.85,
                count=2,
                aspect_ratio="16:9",
                resolution="2K",
                remove_background=False,
            )

            mock_remove_background_ffmpeg.assert_not_called()
            mock_save_metadata_outputs.assert_called_once()
            rows = mock_save_metadata_outputs.call_args.kwargs["rows"]
            self.assertEqual(rows[0]["image_filename"], "img-1.png")
            self.assertEqual(rows[1]["image_filename"], "img-2.png")
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    @mock.patch("main.save_metadata_outputs")
    @mock.patch("main.generate_metadata_text")
    @mock.patch("main.remove_background_ffmpeg")
    @mock.patch("main.save_png_from_bytes")
    @mock.patch("main.generate_image_bytes")
    @mock.patch("main.save_run_config")
    @mock.patch("main.save_prompt")
    @mock.patch("main.create_run_output_dir")
    @mock.patch("main.load_text_asset")
    @mock.patch("main.build_openrouter_metadata_client")
    @mock.patch("main.build_google_client")
    @mock.patch("main.get_openrouter_api_key")
    @mock.patch("main.get_google_auth_mode")
    @mock.patch("main.get_vertex_ai_config")
    def test_run_uses_openrouter_client_for_metadata_when_selected(
        self,
        mock_get_vertex_config,
        mock_get_google_auth_mode,
        mock_get_openrouter_key,
        mock_build_google_client,
        mock_build_openrouter_client,
        mock_load_text_asset,
        mock_create_run_output_dir,
        mock_save_prompt,
        mock_save_run_config,
        mock_generate_image_bytes,
        mock_save_png_from_bytes,
        mock_remove_background_ffmpeg,
        mock_generate_metadata_text,
        mock_save_metadata_outputs,
    ):
        project_root = Path.cwd()
        run_dir = project_root / "output" / "20260403-120000-openrouter"
        shutil.rmtree(run_dir, ignore_errors=True)
        run_dir.mkdir(parents=True)
        mock_create_run_output_dir.return_value = run_dir
        mock_get_google_auth_mode.return_value = "adc"
        mock_get_vertex_config.return_value = {
            "project": "test-project",
            "location": "global",
        }
        mock_load_text_asset.side_effect = ["system prompt", "1. Animals\n7. Food"]
        mock_generate_image_bytes.return_value = b"fake-image"
        mock_generate_metadata_text.return_value = (
            "Title: Example\n"
            "Keywords: one, two\n"
            "Category Code: 7\n"
            "Category Name: Food"
        )
        openrouter_client = object()
        mock_build_openrouter_client.return_value = openrouter_client

        try:
            main.run(
                prompt="example prompt",
                model="gemini-3-pro-image-preview",
                metadata_provider="openrouter",
                metadata_model="qwen/qwen3.6-plus:free",
                project_root=project_root,
                temperature=0.7,
                top_p=0.85,
                count=1,
                aspect_ratio="16:9",
                resolution="2K",
            )

            mock_get_openrouter_key.assert_called_once_with(project_root)
            mock_build_openrouter_client.assert_called_once()
            self.assertEqual(
                mock_generate_metadata_text.call_args.kwargs["provider"],
                "openrouter",
            )
            self.assertIs(
                mock_generate_metadata_text.call_args.kwargs["client"],
                openrouter_client,
            )
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)

    @mock.patch("main.save_metadata_outputs")
    @mock.patch("main.generate_metadata_text")
    @mock.patch("main.remove_background_ffmpeg")
    @mock.patch("main.save_png_from_bytes")
    @mock.patch("main.generate_image_bytes")
    @mock.patch("main.save_run_config")
    @mock.patch("main.save_prompt")
    @mock.patch("main.create_run_output_dir")
    @mock.patch("main.load_text_asset")
    @mock.patch("main.build_google_client")
    @mock.patch("main.get_google_api_key")
    @mock.patch("main.get_google_auth_mode")
    @mock.patch("main.get_vertex_ai_config")
    def test_run_uses_google_api_key_mode_when_selected(
        self,
        mock_get_vertex_config,
        mock_get_google_auth_mode,
        mock_get_google_api_key,
        mock_build_google_client,
        mock_load_text_asset,
        mock_create_run_output_dir,
        mock_save_prompt,
        mock_save_run_config,
        mock_generate_image_bytes,
        mock_save_png_from_bytes,
        mock_remove_background_ffmpeg,
        mock_generate_metadata_text,
        mock_save_metadata_outputs,
    ):
        project_root = Path.cwd()
        run_dir = project_root / "output" / "20260403-120000-api-key"
        shutil.rmtree(run_dir, ignore_errors=True)
        run_dir.mkdir(parents=True)
        mock_create_run_output_dir.return_value = run_dir
        mock_get_google_auth_mode.return_value = "api_key"
        mock_get_google_api_key.return_value = "test-google-key"
        mock_load_text_asset.side_effect = ["system prompt", "1. Animals\n7. Food"]
        mock_generate_image_bytes.return_value = b"fake-image"
        mock_generate_metadata_text.return_value = (
            "Title: Example\n"
            "Keywords: one, two\n"
            "Category Code: 7\n"
            "Category Name: Food"
        )

        try:
            main.run(
                prompt="example prompt",
                model="gemini-3-pro-image-preview",
                metadata_model="gemini-2.5-flash",
                project_root=project_root,
                temperature=0.7,
                top_p=0.85,
                count=1,
                aspect_ratio="16:9",
                resolution="2K",
                metadata_provider="google",
            )

            mock_get_google_api_key.assert_called_once_with(project_root)
            mock_build_google_client.assert_called_once_with(api_key="test-google-key")
            mock_get_vertex_config.assert_not_called()
        finally:
            shutil.rmtree(run_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
