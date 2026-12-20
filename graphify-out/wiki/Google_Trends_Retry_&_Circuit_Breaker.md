# Google Trends Retry & Circuit Breaker

> 23 nodes

## Key Concepts

- **.collect()** (13 connections) — `stock_pipeline/google_trends.py`
- **.fetch_interest_over_time()** (13 connections) — `stock_pipeline/google_trends.py`
- **.fetch_related_queries()** (11 connections) — `stock_pipeline/google_trends.py`
- **.set()** (10 connections) — `stock_pipeline/google_trends.py`
- **._call_with_retry()** (10 connections) — `stock_pipeline/google_trends.py`
- **.fetch_category_trends()** (10 connections) — `stock_pipeline/google_trends.py`
- **.fetch_rss()** (9 connections) — `stock_pipeline/google_trends.py`
- **TrendsDiskCache** (8 connections) — `stock_pipeline/google_trends.py`
- **is_closed_historical_timeframe()** (8 connections) — `stock_pipeline/google_trends.py`
- **.get()** (7 connections) — `stock_pipeline/google_trends.py`
- **.path_for()** (6 connections) — `stock_pipeline/google_trends.py`
- **._sync_cache_stats()** (6 connections) — `stock_pipeline/google_trends.py`
- **Path** (5 connections)
- **._circuit_open()** (4 connections) — `stock_pipeline/google_trends.py`
- **._pace_before_network_request()** (3 connections) — `stock_pipeline/google_trends.py`
- **._sleep()** (3 connections) — `stock_pipeline/google_trends.py`
- **.build_key()** (3 connections) — `stock_pipeline/google_trends.py`
- **.__init__()** (2 connections) — `stock_pipeline/google_trends.py`
- **date** (1 connections)
- **Run an uncached live request with jitter pacing and polite 429 backoff.** (1 connections) — `stock_pipeline/google_trends.py`
- **Discover top & rising queries inside Google Trends categories without seed…** (1 connections) — `stock_pipeline/google_trends.py`
- **Return True when timeframe is an explicit date window ending at least 2 days…** (1 connections) — `stock_pipeline/google_trends.py`
- **JSON disk cache for historical Google Trends queries and RSS snapshots.** (1 connections) — `stock_pipeline/google_trends.py`

## Relationships

- [Google Trends Collector CLI](Google_Trends_Collector_CLI.md) (12 shared connections)
- [Community 75](Community_75.md) (10 shared connections)
- [Google Trends RSS Annotation](Google_Trends_RSS_Annotation.md) (6 shared connections)
- [Community 101](Community_101.md) (5 shared connections)
- [Queue Planner & Trends Helpers](Queue_Planner_&_Trends_Helpers.md) (4 shared connections)
- [Google Trends Backend Protocol](Google_Trends_Backend_Protocol.md) (3 shared connections)
- [Google Trends Keyword Batching](Google_Trends_Keyword_Batching.md) (3 shared connections)
- [Community 83](Community_83.md) (1 shared connections)

## Source Files

- `stock_pipeline/google_trends.py`

## Audit Trail

- EXTRACTED: 76 (84%)
- INFERRED: 14 (16%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*