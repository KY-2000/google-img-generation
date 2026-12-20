# Google Trends Keyword Batching

> 7 nodes

## Key Concepts

- **GoogleTrendsHelpersTests** (5 connections) — `tests/test_google_trends.py`
- **batch_keywords()** (4 connections) — `stock_pipeline/google_trends.py`
- **summarize_series()** (4 connections) — `stock_pipeline/google_trends.py`
- **.test_batch_keywords_deduplicates_and_chunks_by_five()** (2 connections) — `tests/test_google_trends.py`
- **.test_is_closed_historical_timeframe()** (2 connections) — `tests/test_google_trends.py`
- **.test_parse_trends_rss_xml()** (2 connections) — `tests/test_google_trends.py`
- **.test_summarize_series_excludes_partial_tail()** (2 connections) — `tests/test_google_trends.py`

## Relationships

- [Google Trends Retry & Circuit Breaker](Google_Trends_Retry_&_Circuit_Breaker.md) (3 shared connections)
- [Google Trends RSS Annotation](Google_Trends_RSS_Annotation.md) (3 shared connections)
- [Community 101](Community_101.md) (1 shared connections)
- [Google Trends Collector CLI](Google_Trends_Collector_CLI.md) (1 shared connections)
- [Community 75](Community_75.md) (1 shared connections)

## Source Files

- `stock_pipeline/google_trends.py`
- `tests/test_google_trends.py`

## Audit Trail

- EXTRACTED: 15 (100%)
- INFERRED: 0 (0%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*