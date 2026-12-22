"""Disjoint automatic AST sequences. Explicit historic IDs are never rewritten."""
import sys


def bounds():
    if sys.platform == "darwin":
        return 1_000_000, 4_999_999
    if sys.platform == "win32":
        return 5_000_000, 8_999_999
    return 9_000_000, 9_999_999


def next_number(connection, known=()):
    low, high = bounds()
    reserved = connection.execute("SELECT next_number FROM id_allocator WHERE singleton=1").fetchone()[0]
    maximum = connection.execute("""
        SELECT MAX(n) FROM (
            SELECT CAST(SUBSTR(asset_id, 4) AS INTEGER) AS n FROM assets
            UNION ALL
            SELECT CAST(SUBSTR(production_asset_id, 4) AS INTEGER) FROM candidate_topics
        ) WHERE n BETWEEN ? AND ?
    """, (low, high)).fetchone()[0]
    local_max = max((n for n in known if low <= n <= high), default=0)
    # Keep the exhausted sentinel. Never wrap into another device's range.
    return max(low, reserved, (maximum or 0) + 1, local_max + 1)
