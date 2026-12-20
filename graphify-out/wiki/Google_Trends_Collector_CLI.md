# Google Trends Collector CLI

> 22 nodes

## Key Concepts

- **GoogleTrendsCollector** (28 connections) — `stock_pipeline/google_trends.py`
- **fetch_google_trends.py** (18 connections) — `tools/fetch_google_trends.py`
- **main()** (16 connections) — `tools/fetch_google_trends.py`
- **FetchGoogleTrendsCLITests** (11 connections) — `tests/test_google_trends.py`
- **normalize_keywords()** (9 connections) — `stock_pipeline/google_trends.py`
- **format_summary()** (6 connections) — `tools/fetch_google_trends.py`
- **.test_european_geo_presets_and_multi_region_explore()** (5 connections) — `tests/test_google_trends.py`
- **.test_trendspyg_discover_uses_seeds_and_prints_related_rising()** (5 connections) — `tests/test_google_trends.py`
- **resolve_keywords()** (5 connections) — `tools/fetch_google_trends.py`
- **.test_cli_reads_keywords_file_and_writes_report()** (4 connections) — `tests/test_google_trends.py`
- **.test_cli_zero_keyword_auto_discover_scans_rss_categories_and_radar()** (4 connections) — `tests/test_google_trends.py`
- **.test_discover_categories_cached_and_preset_none_skips_iot()** (4 connections) — `tests/test_google_trends.py`
- **.test_expanded_presets_and_list_presets_cli()** (4 connections) — `tests/test_google_trends.py`
- **.test_video_mode_auto_discover_and_youtube_gprop()** (4 connections) — `tests/test_google_trends.py`
- **load_keywords_file()** (4 connections) — `tools/fetch_google_trends.py`
- **parse_args()** (4 connections) — `tools/fetch_google_trends.py`
- **.test_related_queries_auto_widens_delay_and_rss_filters_pokemon_flight()** (3 connections) — `tests/test_google_trends.py`
- **.test_stylized_presets_seven_day_ttl_and_rss_filters()** (3 connections) — `tests/test_google_trends.py`
- **format_presets()** (3 connections) — `tools/fetch_google_trends.py`
- **resolve_delay_bounds()** (3 connections) — `tools/fetch_google_trends.py`
- **Path** (3 connections)
- **Rate-limit-friendly local collector combining Google Trends RSS +…** (1 connections) — `stock_pipeline/google_trends.py`

## Relationships

- [Community 101](Community_101.md) (13 shared connections)
- [Google Trends Retry & Circuit Breaker](Google_Trends_Retry_&_Circuit_Breaker.md) (12 shared connections)
- [Community 1](Community_1.md) (7 shared connections)
- [Queue Planner & Trends Helpers](Queue_Planner_&_Trends_Helpers.md) (6 shared connections)
- [Google Trends RSS Annotation](Google_Trends_RSS_Annotation.md) (5 shared connections)
- [Creative Style & Motion Catalogs](Creative_Style_&_Motion_Catalogs.md) (2 shared connections)
- [Community 83](Community_83.md) (2 shared connections)
- [Google Trends Backend Protocol](Google_Trends_Backend_Protocol.md) (1 shared connections)
- [Google Trends Keyword Batching](Google_Trends_Keyword_Batching.md) (1 shared connections)

## Source Files

- `stock_pipeline/google_trends.py`
- `tests/test_google_trends.py`
- `tools/fetch_google_trends.py`

## Audit Trail

- EXTRACTED: 98 (100%)
- INFERRED: 0 (0%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*