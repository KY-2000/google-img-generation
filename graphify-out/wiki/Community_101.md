# Community 101

> 19 nodes

## Key Concepts

- **test_google_trends.py** (16 connections) — `tests/test_google_trends.py`
- **FakeTrendsBackend** (15 connections) — `tests/test_google_trends.py`
- **GoogleTrendsCollectorTests** (6 connections) — `tests/test_google_trends.py`
- **FakeRateLimitError** (5 connections) — `tests/test_google_trends.py`
- **_StubDataFrame** (5 connections) — `tests/test_google_trends.py`
- **.test_batching_jitter_and_disk_cache_reuse()** (5 connections) — `tests/test_google_trends.py`
- **.test_429_circuit_breaker_stops_hammering_and_keeps_rss()** (4 connections) — `tests/test_google_trends.py`
- **.test_closed_historical_timeframe_persists_past_ttl_until_refresh()** (4 connections) — `tests/test_google_trends.py`
- **.test_related_queries_cached_and_parsed()** (4 connections) — `tests/test_google_trends.py`
- **.test_transient_429_retries_and_recovers()** (4 connections) — `tests/test_google_trends.py`
- **.interest_over_time()** (2 connections) — `tests/test_google_trends.py`
- **.related_queries()** (2 connections) — `tests/test_google_trends.py`
- **.__init__()** (1 connections) — `tests/test_google_trends.py`
- **.__init__()** (1 connections) — `tests/test_google_trends.py`
- **fake_rss()** (1 connections) — `tests/test_google_trends.py`
- **.__init__()** (1 connections) — `tests/test_google_trends.py`
- **.iterrows()** (1 connections) — `tests/test_google_trends.py`
- **.to_dict()** (1 connections) — `tests/test_google_trends.py`
- **Exception** (1 connections)

## Relationships

- [Google Trends Collector CLI](Google_Trends_Collector_CLI.md) (13 shared connections)
- [Google Trends Retry & Circuit Breaker](Google_Trends_Retry_&_Circuit_Breaker.md) (5 shared connections)
- [Community 1](Community_1.md) (5 shared connections)
- [Community 75](Community_75.md) (2 shared connections)
- [Google Trends RSS Annotation](Google_Trends_RSS_Annotation.md) (1 shared connections)
- [Google Trends Backend Protocol](Google_Trends_Backend_Protocol.md) (1 shared connections)
- [Community 83](Community_83.md) (1 shared connections)
- [Google Trends Keyword Batching](Google_Trends_Keyword_Batching.md) (1 shared connections)

## Source Files

- `tests/test_google_trends.py`

## Audit Trail

- EXTRACTED: 48 (89%)
- INFERRED: 6 (11%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*