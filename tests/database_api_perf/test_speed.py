"""
Performance: realistic searches on NEON-scale staging data (tests/db/scale.sql)
must finish well inside API Gateway's 30 s limit.

On 2026-12-16 the first page of East River 2018 in staging took ~30 s (citations
lookup), so users got 503s. These tests time the real handler against data of
the same size and shape. Times on a laptop container are not production times,
so the limit leaves room either way; what they catch is a query going from
~1 s to tens of seconds.
"""
import time

import pytest

from db_api_env import ADMIN, call

LIMIT_S = 3.0   # with the fixes, ~0.1-1 s here; the 2026-12-16 regression is ~8 s here


def timed(path, body):
    t0 = time.perf_counter()
    status, data, _ = call(path, body, claims=ADMIN)
    elapsed = time.perf_counter() - t0
    assert status == 200, data
    print(f"\n  {path} {body} -> {elapsed:.2f} s")
    return data, elapsed


def test_data_is_at_neon_scale():
    d, _ = timed("/query", {"schema": "staging", "limit": 1})
    assert d["total_plots"] == 3900          # staging only; production SHIFT plots are not staged
    assert d["total_traits"] > 60000
    assert d["total_pixel_count"] > 100000


@pytest.mark.parametrize("name,body", [
    ("all staging, first page", {"schema": "staging", "limit": 100}),
    ("East River 2018, first page", {"schema": "staging", "campaign_name": "East River 2018", "limit": 100}),
    ("East River 2018, page 2", {"schema": "staging", "campaign_name": "East River 2018", "limit": 100, "offset": 100}),
    ("NEON, first page", {"schema": "staging", "campaign_name": "NEON", "limit": 100}),
    ("trait filter", {"schema": "staging", "campaign_name": "East River 2018", "limit": 100,
                      "trait_filters": {"trait": ["wet weight"]}}),
    ("granule date filter", {"schema": "staging", "campaign_name": "East River 2018", "limit": 100,
                             "granule_filters": {"acquisition_date_start": "2019-06-20"}}),
    ("trait + granule filters", {"schema": "staging", "limit": 100,
                                 "trait_filters": {"trait": ["wet weight"]},
                                 "granule_filters": {"acquisition_date_end": "2019-06-20"}}),
    ("plot name", {"schema": "staging", "limit": 100, "trait_filters": {"plot_name": "P2_7"}}),
])
def test_linked_query_is_fast(name, body):
    _, elapsed = timed("/query", body)
    assert elapsed < LIMIT_S, f"{name} took {elapsed:.1f} s (limit {LIMIT_S} s)"


def test_download_all_pages_each_fast():
    """The CSV download fetches every page of a campaign; no single page may be slow."""
    body = {"schema": "staging", "campaign_name": "East River 2018", "limit": 100, "format": "json"}
    first, elapsed = timed("/query", {**body, "offset": 0})
    worst = elapsed
    for off in range(100, first["total_plots"], 100):
        _, e = timed("/query", {**body, "offset": off})
        worst = max(worst, e)
    assert worst < LIMIT_S


def test_pixel_footprints_are_fast():
    _, elapsed = timed("/query/pixels", {"schema": "staging", "plot_id": 12007, "granule_id": "SG1_49"})
    assert elapsed < 2.0
