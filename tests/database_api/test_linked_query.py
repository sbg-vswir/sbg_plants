"""
POST /query — the linked plot / trait / granule search.

Every expected value is worked out by hand from tests/db/fixtures.sql (see the
table at the top of that file). These tests check exact scientific answers —
which plots, which traits, which pixels belong to which plot, which citations —
not just that something came back.
"""
import pytest

from db_api_env import ADMIN, USER, call

ALL_DOIS = {"10.1000/overview", "10.1000/rad-ng", "10.1000/shapes-s2",
            "10.1000/method-pl", "10.1000/n-chem", "10.1000/c-data"}


def q(body, claims=None):
    status, data, _ = call("/query", body, claims=claims)
    assert status == 200, data
    return data


def plots_of(data):
    return sorted({f["properties"]["plot_name"] for f in data["plots_geojson"]["features"]})


def dois(data):
    return {c["doi"] for c in data["citations"]}


def granules_by_id(data):
    return {g["granule_id"]: g for g in data["granules"]}


def trait_set(data):
    return sorted((t["plot_name"], t["trait"], float(t["value"])) for t in data["traits"])


# ---------------------------------------------------------------------------
# Unfiltered production search
# ---------------------------------------------------------------------------

def test_totals_unfiltered():
    d = q({"limit": 100})
    assert d["total_plots"] == 4
    assert d["total_traits"] == 4
    assert d["total_granules"] == 2
    assert d["total_pixel_count"] == 8
    # one CSV row per trait per granule over its plot:
    # A: 2 traits x (G1, G2) = 4, B: 1 x G1 = 1, C: 1 x G1 = 1  -> 6
    assert d["total_csv_rows"] == 6
    assert d["truncated"] is False


def test_traits_are_exactly_the_measured_values():
    d = q({"limit": 100})
    assert trait_set(d) == [("A", "lma", 80.0), ("A", "nitrogen", pytest.approx(2.1)),
                            ("B", "nitrogen", 1.5), ("C", "carbon", 45.0)]


def test_each_granule_lists_exactly_its_plots_and_pixels():
    g = granules_by_id(q({"limit": 100}))
    assert set(g) == {"G1", "G2"}
    assert sorted(g["G1"]["plot_ids"]) == [1, 2, 3]
    assert sorted(g["G1"]["pixel_ids"]) == [101, 102, 201, 301, 302, 303]
    assert sorted(g["G2"]["plot_ids"]) == [1, 4]
    assert sorted(g["G2"]["pixel_ids"]) == [111, 401]


def test_pixels_are_attributed_to_their_own_plot():
    """Regression: the CSV once gave every plot the whole granule's pixel list.
    Each plot must map to exactly its own pixels, on each granule."""
    g = granules_by_id(q({"limit": 100}))
    assert g["G1"]["plot_pixel_ids"] == {"1": [101, 102], "2": [201], "3": [301, 302, 303]}
    assert g["G2"]["plot_pixel_ids"] == {"1": [111], "4": [401]}
    assert g["G1"]["plot_pixel_map"] == {"1": 2, "2": 1, "3": 3}
    assert g["G2"]["plot_pixel_map"] == {"1": 1, "4": 1}


def test_per_plot_pixels_add_up_to_the_granule():
    for g in q({"limit": 100})["granules"]:
        per_plot = [p for ids in g["plot_pixel_ids"].values() for p in ids]
        assert sorted(per_plot) == sorted(g["pixel_ids"])          # nothing missing or extra
        assert len(per_plot) == len(set(per_plot))                 # no pixel under two plots
        for pid, ids in g["plot_pixel_ids"].items():
            assert len(ids) == g["plot_pixel_map"][pid]


def test_granule_metadata():
    g = granules_by_id(q({"limit": 100}))
    assert g["G1"]["acquisition_date"].startswith("2022-03-01")
    assert g["G1"]["sensor_name"] == "AVIRIS-NG"
    assert g["G2"]["cloud_type"] == "haze"


def test_every_shape_carries_its_granule():
    d = q({"limit": 100})
    shapes = sorted((f["properties"]["plot_name"], tuple(f["properties"]["granule_ids"]))
                    for f in d["plots_geojson"]["features"])
    assert shapes == [("A", ("G1",)), ("A", ("G2",)), ("B", ("G1",)), ("C", ("G1",)), ("D", ("G2",))]


def test_total_pixel_count_matches_the_granules():
    d = q({"limit": 100})
    assert d["total_pixel_count"] == sum(len(g["pixel_ids"]) for g in d["granules"])


def test_citations_unfiltered():
    d = q({"limit": 100})
    assert dois(d) == ALL_DOIS          # not rad-ais1: no NEON AIS 1 pixels


def test_json_format_also_returns_the_plots():
    d = q({"limit": 100, "format": "json"})
    assert len(d["plots_geojson"]["features"]) == 5


# ---------------------------------------------------------------------------
# Filters: each one must remove exactly the right plots, traits, pixels, DOIs
# ---------------------------------------------------------------------------

def test_plot_name_filter():
    d = q({"limit": 100, "trait_filters": {"plot_name": " B "}})
    assert d["total_plots"] == 1 and plots_of(d) == ["B"]
    assert trait_set(d) == [("B", "nitrogen", 1.5)]
    g = granules_by_id(d)
    assert set(g) == {"G1"}
    assert g["G1"]["pixel_ids"] == [201]                       # not the other plots' pixels
    assert g["G1"]["plot_pixel_ids"] == {"2": [201]}
    assert d["total_pixel_count"] == 1 and d["total_csv_rows"] == 1
    assert dois(d) == {"10.1000/overview", "10.1000/rad-ng", "10.1000/n-chem"}


def test_plot_name_filter_finds_a_plot_without_traits():
    d = q({"limit": 100, "trait_filters": {"plot_name": "D"}})
    assert plots_of(d) == ["D"] and d["total_traits"] == 0 and d["traits"] == []
    assert dois(d) == {"10.1000/overview", "10.1000/rad-ng", "10.1000/method-pl"}


def test_blank_plot_name_is_ignored():
    assert q({"limit": 100, "trait_filters": {"plot_name": "  "}})["total_plots"] == 4


def test_campaign_filter():
    assert q({"limit": 100, "campaign_name": "SHIFT"})["total_plots"] == 4


def test_trait_filter():
    d = q({"limit": 100, "trait_filters": {"trait": ["carbon"]}})
    assert plots_of(d) == ["C"]
    assert trait_set(d) == [("C", "carbon", 45.0)]
    assert dois(d) == {"10.1000/overview", "10.1000/rad-ng", "10.1000/shapes-s2", "10.1000/c-data"}


def test_trait_value_range_filter():
    d = q({"limit": 100, "trait_filters": {"trait": ["nitrogen"], "value": {"min": 2}}})
    assert trait_set(d) == [("A", "nitrogen", pytest.approx(2.1))]


def test_trait_date_alias_filter():
    d = q({"limit": 100, "trait_filters": {"collection_date_start": "2022-03-03"}})
    assert plots_of(d) == ["C"]
    d = q({"limit": 100, "trait_filters": {"collection_date_end": "2022-03-02"}})
    assert plots_of(d) == ["A", "B"]


def test_granule_date_filter():
    d = q({"limit": 100, "granule_filters": {"acquisition_date_start": "2022-03-15"}})
    assert plots_of(d) == ["A", "D"]                           # the plots with pixels on G2
    g = granules_by_id(d)
    assert set(g) == {"G2"} and sorted(g["G2"]["pixel_ids"]) == [111, 401]
    # A's two traits each join G2 only; D has none
    assert d["total_csv_rows"] == 2 and d["total_pixel_count"] == 2
    assert dois(d) == {"10.1000/overview", "10.1000/rad-ng", "10.1000/method-pl", "10.1000/n-chem"}


def test_granule_attribute_filter():
    d = q({"limit": 100, "granule_filters": {"cloud_type": ["haze"]}})
    assert set(granules_by_id(d)) == {"G2"}


def test_trait_and_granule_filters_combine():
    d = q({"limit": 100, "trait_filters": {"trait": ["nitrogen"]},
           "granule_filters": {"acquisition_date_end": "2022-03-15"}})
    assert plots_of(d) == ["A", "B"]                           # nitrogen AND a G1 pixel
    assert set(granules_by_id(d)) == {"G1"}


def test_geojson_area_filter():
    around_c = {"type": "Polygon", "coordinates": [[
        [-119.6981, 34.4999], [-119.6977, 34.4999], [-119.6977, 34.5003],
        [-119.6981, 34.5003], [-119.6981, 34.4999]]]}
    d = q({"limit": 100, "geojson": around_c})
    assert plots_of(d) == ["C"]


def test_no_match_returns_empty_result():
    d = q({"limit": 100, "trait_filters": {"plot_name": "nope"}})
    assert d == {"total_plots": 0, "total_traits": 0, "total_granules": 0, "total_pixel_count": 0,
                 "total_csv_rows": 0, "truncated": False, "plots": [], "traits": [],
                 "granules": [], "citations": []}


def test_filter_on_unknown_column_is_rejected():
    status, body, _ = call("/query", {"trait_filters": {"not_a_column": "x"}})
    assert status == 400 and "not_a_column" in body["error"]


def test_invalid_json_body_is_rejected():
    status, body, _ = call("/query", "{not json")
    assert status == 400


def test_server_error_is_reported_not_raised(monkeypatch):
    from app import main as m

    def boom(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(m, "run_linked_query", boom)
    status, body, _ = call("/query", {})
    assert status == 500 and "db down" in body["error"]


# ---------------------------------------------------------------------------
# Paging: pages together must equal the whole result, with nothing duplicated
# ---------------------------------------------------------------------------

def test_pages_together_equal_the_whole():
    whole = q({"limit": 100})
    p1 = q({"limit": 2, "offset": 0})
    p2 = q({"limit": 2, "offset": 2})
    assert p1["truncated"] is True and p2["truncated"] is False
    for p in (p1, p2):                                          # totals describe the whole result
        for k in ("total_plots", "total_traits", "total_granules", "total_pixel_count", "total_csv_rows"):
            assert p[k] == whole[k]
    assert sorted(plots_of(p1) + plots_of(p2)) == plots_of(whole)
    assert sorted(trait_set(p1) + trait_set(p2)) == trait_set(whole)
    # merged per-plot pixels across pages == the whole
    merged = {}
    for p in (p1, p2):
        for g in p["granules"]:
            merged.setdefault(g["granule_id"], {}).update(g["plot_pixel_ids"])
    assert merged == {g["granule_id"]: g["plot_pixel_ids"] for g in whole["granules"]}


def test_citations_only_on_first_page():
    assert "citations" in q({"limit": 2, "offset": 0})
    assert "citations" not in q({"limit": 2, "offset": 2})


# ---------------------------------------------------------------------------
# Staging: admin only, and shows staged data (plus production DOIs it relies on)
# ---------------------------------------------------------------------------

def test_staging_requires_login():
    status, body, _ = call("/query", {"schema": "staging"})
    assert status == 403


def test_staging_requires_admin():
    status, body, _ = call("/query", {"schema": "staging"}, claims=USER)
    assert status == 403


def test_unknown_schema_is_rejected():
    status, body, _ = call("/query", {"schema": "prod"})
    assert status == 400


def test_staging_as_admin():
    d = q({"schema": "staging", "limit": 100}, claims=ADMIN)
    assert plots_of(d) == ["E"]
    assert trait_set(d) == [("E", "nitrogen", 3.0)]
    g = granules_by_id(d)
    assert set(g) == {"G3"} and g["G3"]["plot_pixel_ids"] == {"5": [501, 502]}
    # staged DOI, plus the production SHIFT DOIs whose rules the staged data meets
    assert dois(d) == {"10.1000/staged-overview", "10.1000/overview", "10.1000/rad-ng", "10.1000/n-chem"}


def test_production_never_shows_staged_data():
    d = q({"limit": 100})
    assert "E" not in plots_of(d)
    assert "G3" not in granules_by_id(d)
