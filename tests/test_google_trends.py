from __future__ import annotations

import json
import random
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import stock_pipeline.google_trends as gt
import tools.fetch_google_trends as cli


SAMPLE_RSS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0">
  <channel>
    <title>Daily Search Trends</title>
    <item>
      <title>autumn watercolor leaves</title>
      <ht:approx_traffic>50,000+</ht:approx_traffic>
      <link>https://trends.google.com/trending/rss?geo=US</link>
      <pubDate>Sun, 29 Nov 2026 08:00:00 -0800</pubDate>
      <ht:picture>https://example.com/thumb.jpg</ht:picture>
      <ht:news_item>
        <ht:news_item_title>Fall Craft Trends</ht:news_item_title>
        <ht:news_item_url>https://example.com/news/1</ht:news_item_url>
        <ht:news_item_source>Design Daily</ht:news_item_source>
      </ht:news_item>
    </item>
    <item>
      <title>winter wedding invitation</title>
      <ht:approx_traffic>2K+</ht:approx_traffic>
      <pubDate>Sun, 29 Nov 2026 07:00:00 -0800</pubDate>
    </item>
  </channel>
</rss>
"""


class FakeRateLimitError(Exception):
    def __init__(self, message: str = "429 Client Error: Too Many Requests"):
        super().__init__(message)
        self.code = 429


class FakeTrendsBackend:
    name = "fake_trendspy"

    def __init__(
        self,
        *,
        fail_times_by_batch: dict[tuple[str, ...], int] | None = None,
        always_rate_limit: bool = False,
    ):
        self.iot_calls: list[list[str]] = []
        self.related_calls: list[str] = []
        self.category_calls: list[int] = []
        self.gprops_seen: list[str] = []
        self._fail_remaining = dict(fail_times_by_batch or {})
        self._always_rate_limit = always_rate_limit

    def interest_over_time(
        self,
        keywords: list[str],
        *,
        geo: str,
        timeframe: str,
        cat: int,
        gprop: str,
    ) -> dict[str, list[dict]]:
        self.iot_calls.append(list(keywords))
        self.gprops_seen.append(gprop)
        key = tuple(keywords)
        if self._always_rate_limit:
            raise FakeRateLimitError()
        if self._fail_remaining.get(key, 0) > 0:
            self._fail_remaining[key] -= 1
            raise FakeRateLimitError()
        result: dict[str, list[dict]] = {}
        for idx, kw in enumerate(keywords):
            base = 20 + idx * 5
            result[kw] = [
                {"date": "2026-10-01T00:00:00", "value": base, "is_partial": False},
                {"date": "2026-10-08T00:00:00", "value": base + 5, "is_partial": False},
                {"date": "2026-10-15T00:00:00", "value": base + 10, "is_partial": False},
                {"date": "2026-10-22T00:00:00", "value": base + 20, "is_partial": False},
                {"date": "2026-10-29T00:00:00", "value": 99, "is_partial": True},
            ]
        return result

    def related_queries(
        self,
        keyword: str,
        *,
        geo: str,
        timeframe: str,
        cat: int,
        gprop: str,
    ) -> dict[str, list[dict]]:
        if keyword == "":
            self.category_calls.append(cat)
        else:
            self.related_calls.append(keyword)
        self.gprops_seen.append(gprop)
        if self._always_rate_limit:
            raise FakeRateLimitError()
        if keyword == "":
            return {
                "top": [{"query": f"cat{cat} top design", "value": 100}],
                "rising": [
                    {
                        "query": f"cat{cat} rising pattern",
                        "value": 200 + cat,
                        "formatted_value": f"+{200 + cat}%",
                    }
                ],
            }
        return {
            "top": [{"query": f"{keyword} background", "value": 100}],
            "rising": [{"query": f"{keyword} seamless", "value": 450}],
        }


class GoogleTrendsHelpersTests(unittest.TestCase):
    def test_parse_trends_rss_xml(self):
        items = gt.parse_trends_rss_xml(SAMPLE_RSS_XML, geo="us")
        self.assertEqual(len(items), 2)
        first = items[0]
        self.assertEqual(first["geo"], "US")
        self.assertEqual(first["title"], "autumn watercolor leaves")
        self.assertEqual(first["approx_traffic"], "50,000+")
        self.assertEqual(first["approx_traffic_num"], 50000)
        self.assertEqual(len(first["news_items"]), 1)
        self.assertEqual(first["news_items"][0]["source"], "Design Daily")
        self.assertEqual(items[1]["approx_traffic_num"], 2000)

    def test_batch_keywords_deduplicates_and_chunks_by_five(self):
        keywords = [
            " floral pattern ",
            "coffee illustration",
            "FLORAL PATTERN",
            "christmas clipart",
            "tea menu",
            "watercolor rose",
            "minimalist frame",
            "",
            "bakery doodle",
        ]
        batches = gt.batch_keywords(keywords, batch_size=5)
        self.assertEqual(
            batches,
            [
                ["floral pattern", "coffee illustration", "christmas clipart", "tea menu", "watercolor rose"],
                ["minimalist frame", "bakery doodle"],
            ],
        )
        with self.assertRaises(ValueError):
            gt.batch_keywords(keywords, batch_size=6)
        with self.assertRaises(ValueError):
            gt.batch_keywords(keywords, batch_size=0)

    def test_is_closed_historical_timeframe(self):
        today = date(2026, 11, 29)
        self.assertTrue(gt.is_closed_historical_timeframe("2025-01-01 2025-12-31", today=today))
        self.assertFalse(gt.is_closed_historical_timeframe("2026-11-01 2026-11-28", today=today))
        self.assertFalse(gt.is_closed_historical_timeframe("today 12-m", today=today))

    def test_summarize_series_excludes_partial_tail(self):
        points = [
            {"date": "2026-10-01", "value": 20, "is_partial": False},
            {"date": "2026-10-08", "value": 20, "is_partial": False},
            {"date": "2026-10-15", "value": 40, "is_partial": False},
            {"date": "2026-10-22", "value": 40, "is_partial": False},
            {"date": "2026-10-29", "value": 99, "is_partial": True},
        ]
        summary = gt.summarize_series(points)
        self.assertEqual(summary["points"], 4)
        self.assertEqual(summary["partial_points_excluded"], 1)
        self.assertEqual(summary["latest"], 40)
        self.assertEqual(summary["max"], 40)
        self.assertEqual(summary["recent_avg"], 40.0)
        self.assertEqual(summary["prior_avg"], 20.0)
        self.assertEqual(summary["momentum_pct"], 100.0)


class GoogleTrendsCollectorTests(unittest.TestCase):
    def test_batching_jitter_and_disk_cache_reuse(self):
        sleeps: list[float] = []
        now = [1_000_000.0]
        backend = FakeTrendsBackend()
        rss_calls: list[str] = []

        def fake_rss(geo: str) -> str:
            rss_calls.append(geo)
            return SAMPLE_RSS_XML

        with tempfile.TemporaryDirectory() as tmpdir:
            collector = gt.GoogleTrendsCollector(
                cache_dir=Path(tmpdir) / "cache",
                client=backend,
                rss_fetcher=fake_rss,
                delay_min=3.0,
                delay_max=5.0,
                sleep_fn=sleeps.append,
                rng=random.Random(42),
                clock_fn=lambda: now[0],
            )
            keywords = [f"kw_{i}" for i in range(7)]
            report1 = collector.collect(
                keywords=keywords,
                geo="US",
                rss_geos=["US"],
                timeframe="today 12-m",
                include_rss=True,
                include_related=False,
            )

            # 1 RSS request + 2 batched IOT requests (5 + 2) = 3 live calls -> 2 jitter sleeps between them
            self.assertEqual(rss_calls, ["US"])
            self.assertEqual(len(backend.iot_calls), 2)
            self.assertEqual(len(backend.iot_calls[0]), 5)
            self.assertEqual(len(backend.iot_calls[1]), 2)
            self.assertEqual(report1["stats"]["network_requests"], 3)
            self.assertEqual(report1["stats"]["cache_hits"], 0)
            self.assertEqual(len(sleeps), 2)
            for duration in sleeps:
                self.assertGreaterEqual(duration, 3.0)
                self.assertLessEqual(duration, 5.0)
            self.assertEqual(len(report1["interest_over_time"]["keywords"]), 7)
            # Partial value (99) must not leak into max/latest summary
            self.assertEqual(report1["interest_over_time"]["keywords"]["kw_0"]["summary"]["latest"], 40)

            # Second collector against the same disk cache should make ZERO live requests and ZERO sleeps
            sleeps_second: list[float] = []
            backend2 = FakeTrendsBackend()
            collector2 = gt.GoogleTrendsCollector(
                cache_dir=Path(tmpdir) / "cache",
                client=backend2,
                rss_fetcher=fake_rss,
                delay_min=3.0,
                delay_max=5.0,
                sleep_fn=sleeps_second.append,
                rng=random.Random(42),
                clock_fn=lambda: now[0] + 60.0,
            )
            report2 = collector2.collect(
                keywords=keywords,
                geo="US",
                rss_geos=["US"],
                timeframe="today 12-m",
                include_rss=True,
                include_related=False,
            )
            self.assertEqual(backend2.iot_calls, [])
            self.assertEqual(report2["stats"]["network_requests"], 0)
            self.assertEqual(report2["stats"]["cache_hits"], 3)
            self.assertEqual(sleeps_second, [])
            self.assertTrue(report2["rss"][0]["from_cache"])
            self.assertTrue(report2["interest_over_time"]["keywords"]["kw_0"]["from_cache"])

    def test_closed_historical_timeframe_persists_past_ttl_until_refresh(self):
        now = [1_000_000.0]
        backend = FakeTrendsBackend()
        with tempfile.TemporaryDirectory() as tmpdir:
            collector = gt.GoogleTrendsCollector(
                cache_dir=Path(tmpdir) / "cache",
                client=backend,
                delay_min=0.0,
                delay_max=0.0,
                cache_ttl_seconds=60.0,
                sleep_fn=lambda _: None,
                clock_fn=lambda: now[0],
            )
            collector.fetch_interest_over_time(["floral pattern"], timeframe="2025-01-01 2025-12-31")
            self.assertEqual(len(backend.iot_calls), 1)

            # Advance clock far past normal TTL (10 days); closed history should still hit cache
            now[0] += 86400.0 * 10
            res = collector.fetch_interest_over_time(["floral pattern"], timeframe="2025-01-01 2025-12-31")
            self.assertEqual(len(backend.iot_calls), 1)
            self.assertTrue(res["batches"][0]["from_cache"])

            # Explicit refresh bypasses cache
            res_refresh = collector.fetch_interest_over_time(
                ["floral pattern"], timeframe="2025-01-01 2025-12-31", refresh=True
            )
            self.assertEqual(len(backend.iot_calls), 2)
            self.assertFalse(res_refresh["batches"][0]["from_cache"])

    def test_transient_429_retries_and_recovers(self):
        sleeps: list[float] = []
        batch = ("floral pattern", "coffee illustration")
        backend = FakeTrendsBackend(fail_times_by_batch={batch: 1})
        with tempfile.TemporaryDirectory() as tmpdir:
            collector = gt.GoogleTrendsCollector(
                cache_dir=Path(tmpdir) / "cache",
                client=backend,
                delay_min=1.0,
                delay_max=1.0,
                max_retries=2,
                backoff_base=4.0,
                sleep_fn=sleeps.append,
                rng=random.Random(7),
            )
            result = collector.fetch_interest_over_time(batch, geo="US")
            self.assertEqual(result["batches"][0]["status"], "ok")
            self.assertEqual(len(backend.iot_calls), 2)
            self.assertFalse(collector.stats.rate_limited)
            self.assertGreaterEqual(len(sleeps), 1)

    def test_429_circuit_breaker_stops_hammering_and_keeps_rss(self):
        backend = FakeTrendsBackend(always_rate_limit=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            collector = gt.GoogleTrendsCollector(
                cache_dir=Path(tmpdir) / "cache",
                client=backend,
                rss_fetcher=lambda _geo: SAMPLE_RSS_XML,
                delay_min=0.0,
                delay_max=0.0,
                max_retries=0,
                max_rate_limit_errors=1,
                sleep_fn=lambda _: None,
            )
            report = collector.collect(
                keywords=[f"kw_{i}" for i in range(12)],  # 3 batches: 5 + 5 + 2
                rss_geos=["US"],
                include_rss=True,
                include_related=True,
            )
            self.assertTrue(report["stats"]["rate_limited"])
            self.assertEqual(report["rss"][0]["status"], "ok")
            self.assertEqual(report["rss"][0]["item_count"], 2)
            # Only the first batch hit the network; remaining 2 batches and related queries were skipped
            self.assertEqual(len(backend.iot_calls), 1)
            self.assertEqual(backend.related_calls, [])
            statuses = [b["status"] for b in report["interest_over_time"]["batches"]]
            self.assertEqual(statuses, ["rate_limited", "skipped_due_to_rate_limit", "skipped_due_to_rate_limit"])

    def test_related_queries_cached_and_parsed(self):
        backend = FakeTrendsBackend()
        with tempfile.TemporaryDirectory() as tmpdir:
            collector = gt.GoogleTrendsCollector(
                cache_dir=Path(tmpdir) / "cache",
                client=backend,
                delay_min=0.0,
                delay_max=0.0,
                sleep_fn=lambda _: None,
            )
            first = collector.fetch_related_queries(["floral pattern"])
            self.assertEqual(first["floral pattern"]["status"], "ok")
            self.assertEqual(first["floral pattern"]["rising"][0]["query"], "floral pattern seamless")
            second = collector.fetch_related_queries(["floral pattern"])
            self.assertTrue(second["floral pattern"]["from_cache"])
            self.assertEqual(len(backend.related_calls), 1)


class _StubDataFrame:
    def __init__(self, columns: list[str], rows: list[tuple[str, dict]]):
        self.columns = columns
        self._rows = rows
        self.empty = len(rows) == 0

    def iterrows(self):
        return iter(self._rows)

    def to_dict(self, orient: str = "records"):
        assert orient == "records"
        return [dict(row) for _, row in self._rows]


class BackendAdaptersTests(unittest.TestCase):
    def test_trendspy_backend_dataframe_parsing(self):
        fake_client = mock.MagicMock()
        fake_client.interest_over_time.return_value = _StubDataFrame(
            columns=["floral pattern", "coffee illustration", "isPartial"],
            rows=[
                ("2026-10-01T00:00:00", {"floral pattern": 60, "coffee illustration": 35, "isPartial": False}),
                ("2026-10-08T00:00:00", {"floral pattern": 75, "coffee illustration": 40, "isPartial": True}),
            ],
        )
        fake_client.related_queries.return_value = {
            "top": _StubDataFrame(["query", "value"], [("0", {"query": "seamless floral", "value": 100})]),
            "rising": _StubDataFrame(["query", "value"], [("0", {"query": "botanical floral vector", "value": 320})]),
        }
        backend = gt.TrendspyBackend(client=fake_client)
        iot = backend.interest_over_time(
            ["floral pattern", "coffee illustration"],
            geo="US",
            timeframe="today 12-m",
            cat=0,
            gprop="",
        )
        self.assertEqual(len(iot["floral pattern"]), 2)
        self.assertFalse(iot["floral pattern"][0]["is_partial"])
        self.assertTrue(iot["floral pattern"][1]["is_partial"])
        self.assertEqual(iot["coffee illustration"][0]["value"], 35)
        rel = backend.related_queries("floral pattern", geo="US", timeframe="today 12-m", cat=0, gprop="")
        self.assertEqual(rel["top"][0]["query"], "seamless floral")
        self.assertEqual(rel["rising"][0]["value"], 320)

    def test_trendspy_backend_forwards_nonzero_request_delay(self):
        fake_mod = mock.MagicMock()
        with mock.patch.object(gt.importlib, "import_module", return_value=fake_mod):
            backend = gt.TrendspyBackend(language="en", request_delay=5.0)
            backend._ensure_client()
        fake_mod.Trends.assert_called_once_with(language="en", request_delay=5.0, max_retries=1)

    def test_trendspyg_backend_comparison_and_single_keyword(self):
        fake_mod = mock.MagicMock()
        fake_mod.download_google_trends_interest_over_time.return_value = [
            {"date": "2026-10-01T00:00:00", "value": 42, "is_partial": False},
        ]
        fake_mod.download_google_trends_comparison.return_value = {
            "interest_over_time": [
                {
                    "date": "2026-10-01T00:00:00",
                    "values": {"coffee": 80, "matcha": 55},
                    "is_partial": False,
                }
            ]
        }
        fake_mod.download_google_trends_explore.return_value = {
            "related_queries": {
                "top": [{"query": "coffee icon", "value": 100, "formatted_value": "100"}],
                "rising": [{"query": "iced coffee vector", "value": 500, "formatted_value": "+500%"}],
            }
        }
        backend = gt.TrendspygBackend(engine="http", module=fake_mod)
        single = backend.interest_over_time(["coffee"], geo="US", timeframe="today 12-m", cat=0, gprop="")
        self.assertEqual(single["coffee"][0]["value"], 42)
        multi = backend.interest_over_time(["coffee", "matcha"], geo="US", timeframe="today 12-m", cat=0, gprop="")
        self.assertEqual(multi["coffee"][0]["value"], 80)
        self.assertEqual(multi["matcha"][0]["value"], 55)
        rel = backend.related_queries("coffee", geo="US", timeframe="today 12-m", cat=0, gprop="")
        self.assertEqual(rel["rising"][0]["query"], "iced coffee vector")


class FetchGoogleTrendsCLITests(unittest.TestCase):
    def test_cli_reads_keywords_file_and_writes_report(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            kw_file = tmp / "keywords.txt"
            kw_file.write_text("# comment\nfloral pattern\ncoffee illustration\n", encoding="utf-8")
            output_path = tmp / "report.json"

            collector = gt.GoogleTrendsCollector(
                cache_dir=tmp / "cache",
                client=FakeTrendsBackend(),
                rss_fetcher=lambda _geo: SAMPLE_RSS_XML,
                delay_min=0.0,
                delay_max=0.0,
                sleep_fn=lambda _: None,
            )
            exit_code = cli.main(
                [
                    "--keywords-file",
                    str(kw_file),
                    "--keywords",
                    "bakery doodle, tea menu",
                    "--rss-geos",
                    "US",
                    "--output",
                    str(output_path),
                    "--quiet",
                ],
                collector=collector,
            )
            self.assertEqual(exit_code, 0)
            self.assertTrue(output_path.is_file())
            data = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(data["rss"][0]["item_count"], 2)
            self.assertEqual(
                sorted(data["interest_over_time"]["keywords"].keys()),
                ["bakery doodle", "coffee illustration", "floral pattern", "tea menu"],
            )

    def test_cli_zero_keyword_auto_discover_scans_rss_categories_and_radar(self):
        mixed_rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0">
          <channel>
            <item>
              <title>titans vs jaguars</title>
              <ht:approx_traffic>200,000+</ht:approx_traffic>
              <ht:news_item>
                <ht:news_item_title>NFL Week 12 odds</ht:news_item_title>
                <ht:news_item_source>Yahoo Sports</ht:news_item_source>
              </ht:news_item>
            </item>
            <item>
              <title>christmas gift wrapping ideas</title>
              <ht:approx_traffic>50,000+</ht:approx_traffic>
            </item>
            <item>
              <title>nordic ceramic studio</title>
              <ht:approx_traffic>10,000+</ht:approx_traffic>
            </item>
          </channel>
        </rss>
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            output_path = tmp / "discover.json"
            backend = FakeTrendsBackend()
            collector = gt.GoogleTrendsCollector(
                cache_dir=tmp / "cache",
                client=backend,
                rss_fetcher=lambda _geo: mixed_rss,
                delay_min=0.0,
                delay_max=0.0,
                sleep_fn=lambda _: None,
            )
            # Zero manual keywords: should auto-enable --discover (RSS + default categories + stock_radar preset)
            exit_code = cli.main(["--rss-geos", "US", "--output", str(output_path), "--quiet"], collector=collector)
            self.assertEqual(exit_code, 0)
            data = json.loads(output_path.read_text(encoding="utf-8"))

            # Scanned all default stock categories without seed keywords
            self.assertEqual(backend.category_calls, list(gt.DEFAULT_DISCOVERY_CATEGORIES.keys()))
            # Batched 15 stock_radar keywords into 3 batches of 5
            self.assertEqual(len(backend.iot_calls), 3)
            self.assertEqual([len(b) for b in backend.iot_calls], [5, 5, 5])

            highlights = data["discover_highlights"]
            self.assertEqual(highlights["rss_counts"], {"CANDIDATE": 1, "REVIEW": 1, "NOISE": 1})
            self.assertEqual(
                [item["title"] for item in highlights["rss_candidates"]],
                ["christmas gift wrapping ideas", "nordic ceramic studio"],
            )
            # Highest category_id produced highest rising score (200 + 678 = 878)
            self.assertEqual(highlights["category_rising"][0]["category_id"], 678)
            self.assertEqual(len(highlights["radar_ranked"]), 15)

    def test_discover_categories_cached_and_preset_none_skips_iot(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            out1 = tmp / "r1.json"
            out2 = tmp / "r2.json"
            backend = FakeTrendsBackend()
            collector = gt.GoogleTrendsCollector(
                cache_dir=tmp / "cache",
                client=backend,
                rss_fetcher=lambda _geo: SAMPLE_RSS_XML,
                delay_min=0.0,
                delay_max=0.0,
                sleep_fn=lambda _: None,
            )
            cli.main(
                ["--discover", "--preset", "none", "--discover-cats", "24", "678", "--output", str(out1), "--quiet"],
                collector=collector,
            )
            self.assertEqual(backend.category_calls, [24, 678])
            self.assertEqual(backend.iot_calls, [])

            # Second run hits disk cache for both categories and RSS
            cli.main(
                ["--discover", "--preset", "none", "--discover-cats", "24", "678", "--output", str(out2), "--quiet"],
                collector=collector,
            )
            self.assertEqual(backend.category_calls, [24, 678])
            data2 = json.loads(out2.read_text(encoding="utf-8"))
            self.assertTrue(all(entry["from_cache"] for entry in data2["category_trends"]))

    def test_trendspyg_discover_uses_seeds_and_prints_related_rising(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            output_path = tmp / "trendspyg_discover.json"
            backend = FakeTrendsBackend()
            collector = gt.GoogleTrendsCollector(
                cache_dir=tmp / "cache",
                client=backend,
                rss_fetcher=lambda _geo: SAMPLE_RSS_XML,
                delay_min=0.0,
                delay_max=0.0,
                sleep_fn=lambda _: None,
            )
            exit_code = cli.main(
                ["--backend", "trendspyg", "--discover", "--output", str(output_path), "--quiet"],
                collector=collector,
            )
            self.assertEqual(exit_code, 0)
            # trendspyg discovery skips empty-string category calls and uses discover_seeds + related_queries
            self.assertEqual(backend.category_calls, [])
            self.assertEqual(backend.related_calls, list(gt.KEYWORD_PRESETS["discover_seeds"]))
            data = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(len(data["discover_highlights"]["related_rising"]), len(gt.KEYWORD_PRESETS["discover_seeds"]))
            summary_text = cli.format_summary(data, output_path)
            self.assertIn("Related rising queries", summary_text)
            self.assertIn("clipart seamless", summary_text)
            self.assertEqual(gt.KNOWN_CATEGORY_NAMES[574], "Stock Photography")
            self.assertEqual(gt.KNOWN_CATEGORY_NAMES[290], "Packaging")

    def test_expanded_presets_and_list_presets_cli(self):
        expected = {
            "stock_radar",
            "patterns_textiles",
            "cards_stationery",
            "food_packaging",
            "seasonal_2027",
            "discover_seeds",
            "discover_seeds_deep",
            "evergreen",
            "seasonal",
            "video_radar",
            "video_motion_backgrounds",
            "video_broll_lifestyle",
            "video_discover_seeds",
        }
        self.assertTrue(expected.issubset(set(gt.KEYWORD_PRESETS.keys())))
        for name, terms in gt.KEYWORD_PRESETS.items():
            normalized = gt.normalize_keywords(terms)
            self.assertEqual(len(normalized), len(terms), f"duplicate or blank term in preset {name}")
            self.assertEqual(len(terms) % 5, 0, f"preset {name} should be a multiple of 5 for crisp batching")
        self.assertEqual(cli.main(["--list-presets"]), 0)
        text = cli.format_presets()
        for name in expected:
            self.assertIn(name, text)
        for geo_preset in ("global_stock", "eu_core", "eu_full", "english_core", "us_my"):
            self.assertIn(geo_preset, text)

    def test_european_geo_presets_and_multi_region_explore(self):
        rss_geos_seen: list[str] = []
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            output_path = tmp / "eu_multi.json"
            backend = FakeTrendsBackend()
            collector = gt.GoogleTrendsCollector(
                cache_dir=tmp / "cache",
                client=backend,
                rss_fetcher=lambda geo: (rss_geos_seen.append(geo) or SAMPLE_RSS_XML),
                delay_min=0.0,
                delay_max=0.0,
                sleep_fn=lambda _: None,
            )
            exit_code = cli.main(
                [
                    "--backend",
                    "trendspyg",
                    "--preset",
                    "evergreen",
                    "--geo-preset",
                    "eu_core",
                    "--explore-geos",
                    "GB",
                    "DE",
                    "FR",
                    "--include-related",
                    "--output",
                    str(output_path),
                    "--quiet",
                ],
                collector=collector,
            )
            self.assertEqual(exit_code, 0)
            self.assertEqual(rss_geos_seen, ["GB", "DE", "FR", "NL"])
            data = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(data["settings"]["explore_geos"], ["GB", "DE", "FR"])
            self.assertEqual(data["settings"]["rss_geos"], ["GB", "DE", "FR", "NL"])
            self.assertEqual(sorted(data["regional_explore"].keys()), ["DE", "FR", "GB"])
            summary_text = cli.format_summary(data, output_path)
            self.assertIn("Multi-region Explore comparison (GB, DE, FR)", summary_text)
            self.assertIn("[DE] Rising:", summary_text)

    def test_related_queries_auto_widens_delay_and_rss_filters_pokemon_flight(self):
        self.assertEqual(cli.resolve_delay_bounds(None, None, include_related=False), (3.0, 6.0))
        self.assertEqual(cli.resolve_delay_bounds(None, None, include_related=True), (7.0, 10.0))
        self.assertEqual(cli.resolve_delay_bounds(5.0, 8.0, include_related=True), (5.0, 8.0))
        self.assertEqual(cli.resolve_delay_bounds(12.0, None, include_related=True), (12.0, 12.0))
        self.assertEqual(
            gt.classify_rss_item({"title": "pokemon 30th anniversary", "news_items": [{"title": "Retro"}]} )["commercial_fit"],
            "NOISE",
        )
        self.assertEqual(
            gt.classify_rss_item({"title": "sunday post thanksgiving flight status", "news_items": []})["commercial_fit"],
            "NOISE",
        )
        self.assertEqual(
            gt.classify_rss_item({"title": "northern lights aurora timelapse", "news_items": []})["commercial_fit"],
            "CANDIDATE",
        )

    def test_video_mode_auto_discover_and_youtube_gprop(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            out_web = tmp / "video_web.json"
            backend_web = FakeTrendsBackend()
            collector_web = gt.GoogleTrendsCollector(
                cache_dir=tmp / "cache_web",
                client=backend_web,
                rss_fetcher=lambda _geo: SAMPLE_RSS_XML,
                delay_min=0.0,
                delay_max=0.0,
                sleep_fn=lambda _: None,
            )
            exit_web = cli.main(["--video", "--rss-geos", "US", "--output", str(out_web), "--quiet"], collector=collector_web)
            self.assertEqual(exit_web, 0)
            self.assertEqual(backend_web.category_calls, list(gt.VIDEO_DISCOVERY_CATEGORIES.keys()))
            self.assertEqual([len(b) for b in backend_web.iot_calls], [5, 5, 5])
            web_data = json.loads(out_web.read_text(encoding="utf-8"))
            self.assertEqual(len(web_data["interest_over_time"]["keywords"]), 15)
            self.assertIn("motion background", web_data["interest_over_time"]["keywords"])

            out_yt = tmp / "video_yt.json"
            backend_yt = FakeTrendsBackend()
            collector_yt = gt.GoogleTrendsCollector(
                cache_dir=tmp / "cache_yt",
                client=backend_yt,
                rss_fetcher=lambda _geo: SAMPLE_RSS_XML,
                delay_min=0.0,
                delay_max=0.0,
                sleep_fn=lambda _: None,
            )
            exit_yt = cli.main(
                [
                    "--video",
                    "--backend",
                    "trendspyg",
                    "--gprop",
                    "youtube",
                    "--rss-geos",
                    "US",
                    "--output",
                    str(out_yt),
                    "--quiet",
                ],
                collector=collector_yt,
            )
            self.assertEqual(exit_yt, 0)
            self.assertEqual(backend_yt.category_calls, [])
            self.assertEqual(backend_yt.related_calls, list(gt.KEYWORD_PRESETS["video_discover_seeds"]))
            self.assertTrue(backend_yt.gprops_seen)
            self.assertTrue(all(gp == "youtube" for gp in backend_yt.gprops_seen))
            yt_data = json.loads(out_yt.read_text(encoding="utf-8"))
            self.assertEqual(yt_data["settings"]["gprop"], "youtube")
            self.assertEqual(gt.KNOWN_CATEGORY_NAMES[1117], "Film & TV Production")
            self.assertEqual(gt.KNOWN_CATEGORY_NAMES[211], "Online Video")

    def test_stylized_presets_seven_day_ttl_and_rss_filters(self):
        self.assertIn("icon_sets_stylized", gt.KEYWORD_PRESETS)
        self.assertIn("stylized_discover_seeds", gt.KEYWORD_PRESETS)
        self.assertEqual(len(gt.KEYWORD_PRESETS["icon_sets_stylized"]), 15)
        self.assertEqual(len(gt.KEYWORD_PRESETS["stylized_discover_seeds"]), 10)
        self.assertEqual(gt.DEFAULT_CACHE_TTL_SECONDS, 604800.0)
        parsed = cli.parse_args([])
        self.assertEqual(parsed.cache_ttl_hours, 168.0)

        # Stylized 2D/3D cues should be promoted to CANDIDATE
        for title in ("3d clay icon set", "kawaii sticker pack", "isometric vector icons"):
            classified = gt.classify_rss_item({"title": title, "news_items": []})
            self.assertEqual(classified["commercial_fit"], "CANDIDATE", f"expected CANDIDATE for {title!r}")

        # Observed sports/entertainment/lottery noise should be demoted to NOISE
        for title in ("la mansion vip tabla", "ketua jurulatih baru", "hot fm live", "magnum 4d result"):
            classified = gt.classify_rss_item({"title": title, "news_items": []})
            self.assertEqual(classified["commercial_fit"], "NOISE", f"expected NOISE for {title!r}")

    def test_rising_query_ip_noise_filter_and_clean_stylized_seeds(self):
        seeds = gt.KEYWORD_PRESETS["stylized_discover_seeds"]
        self.assertNotIn("claymation", seeds)
        self.assertIn("3d clay icons", seeds)
        self.assertEqual(len(seeds), 10)

        # Exact movie/IP/brand/question noise observed in live US runs must be filtered out
        noisy_queries = [
            "rudolph claymation characters",
            "is coraline claymation",
            "will vinton's claymation christmas",
            "old claymation christmas movies",
            "claymation christmas california raisins",
            "hanz de fuko claymation",
            "chicken run claymation",
            "hello kitty cute stickers",
            "whatsapp cute stickers",
            "how to draw vector icons",
        ]
        for q in noisy_queries:
            self.assertTrue(gt.is_rising_query_noise(q), f"expected noise for {q!r}")

        clean_queries = [
            "cute aesthetic stickers",
            "cute food stickers",
            "claymation shoes",
            "watercolor autumn clipart",
            "minimalist coffee vector icons",
        ]
        for q in clean_queries:
            self.assertFalse(gt.is_rising_query_noise(q), f"expected clean commercial hit for {q!r}")

        # build_discover_highlights should filter related_rising and report filtered_counts
        related_section = {
            "cute stickers": {
                "status": "ok",
                "rising": [
                    {"query": "rudolph claymation characters", "value": "Breakout", "formatted_value": "Breakout"},
                    {"query": "is coraline claymation", "value": "Breakout", "formatted_value": "Breakout"},
                    {"query": "hanz de fuko claymation", "value": 600, "formatted_value": "+600%"},
                    {"query": "cute aesthetic stickers", "value": 60, "formatted_value": "+60%"},
                    {"query": "cute food stickers", "value": 60, "formatted_value": "+60%"},
                ],
            }
        }
        highlights = gt.build_discover_highlights([], [], {"keywords": {}}, related_section)
        self.assertEqual(
            [row["query"] for row in highlights["related_rising"]],
            ["cute aesthetic stickers", "cute food stickers"],
        )
        self.assertEqual(highlights["filtered_counts"]["related_rising"], 3)

        # CLI format_summary prints the filtered count note
        summary_text = cli.format_summary(
            {
                "backend": "trendspyg",
                "stats": {"network_requests": 0, "cache_hits": 10, "total_sleep_seconds": 0.0, "rate_limited": False},
                "rss": [],
                "discover_highlights": highlights,
            },
            Path("report.json"),
        )
        self.assertIn("filtered 3 IP/noise", summary_text)
        self.assertNotIn("coraline", summary_text)

        # Even pre-existing cached Trends reports get filtered inside queue_planner.compact_trends_reports
        from stock_pipeline.queue_planner import compact_trends_reports

        with tempfile.TemporaryDirectory() as tmpdir:
            legacy_report = Path(tmpdir) / "google_trends_20261219_r124607.json"
            legacy_report.write_text(
                json.dumps(
                    {
                        "generated_at": "2026-12-19T12:46:07+08:00",
                        "settings": {"geo": "US", "gprop": "images", "timeframe": "today 3-m"},
                        "stats": {"rate_limited": False},
                        "discover_highlights": {
                            "related_rising": [
                                {"seed_keyword": "claymation", "query": "chicken run claymation", "formatted_value": "+60%"},
                                {"seed_keyword": "cute stickers", "query": "cute food stickers", "formatted_value": "+60%"},
                            ],
                            "category_rising": [],
                            "radar_ranked": [],
                            "rss_candidates": [],
                        },
                        "related_queries": {
                            "cute stickers": {
                                "status": "ok",
                                "top": [
                                    {"query": "hello kitty stickers", "value": 100},
                                    {"query": "cute pastel food stickers", "value": 80},
                                ],
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            compact = compact_trends_reports([legacy_report])
            self.assertEqual([r["query"] for r in compact["related_rising"]], ["cute food stickers"])
            self.assertEqual([r["query"] for r in compact["related_top"]], ["cute pastel food stickers"])


if __name__ == "__main__":
    unittest.main()



