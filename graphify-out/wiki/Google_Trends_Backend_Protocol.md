# Google Trends Backend Protocol

> 9 nodes

## Key Concepts

- **.__init__()** (7 connections) — `stock_pipeline/google_trends.py`
- **TrendsBackend** (6 connections) — `stock_pipeline/google_trends.py`
- **create_trends_backend()** (5 connections) — `stock_pipeline/google_trends.py`
- **Random** (5 connections)
- **CollectorStats** (3 connections) — `stock_pipeline/google_trends.py`
- **.to_dict()** (3 connections) — `stock_pipeline/google_trends.py`
- **.interest_over_time()** (2 connections) — `stock_pipeline/google_trends.py`
- **.related_queries()** (2 connections) — `stock_pipeline/google_trends.py`
- **Protocol** (1 connections)

## Relationships

- [Community 75](Community_75.md) (5 shared connections)
- [Google Trends RSS Annotation](Google_Trends_RSS_Annotation.md) (4 shared connections)
- [Google Trends Retry & Circuit Breaker](Google_Trends_Retry_&_Circuit_Breaker.md) (3 shared connections)
- [Community 1](Community_1.md) (2 shared connections)
- [Google Trends Collector CLI](Google_Trends_Collector_CLI.md) (1 shared connections)
- [Community 101](Community_101.md) (1 shared connections)

## Source Files

- `stock_pipeline/google_trends.py`

## Audit Trail

- EXTRACTED: 24 (96%)
- INFERRED: 1 (4%)
- AMBIGUOUS: 0 (0%)

---

*Part of the graphify knowledge wiki. See [index](index.md) to navigate.*