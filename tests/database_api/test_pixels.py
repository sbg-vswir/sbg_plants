"""
POST /query/pixels — footprints of one plot's pixels on one granule.

The essential guarantee: only that plot's pixels on that granule come back,
each where the database says it is.
"""
import math

import pytest

from db_api_env import ADMIN, USER, call


def px(body, claims=None):
    status, data, _ = call("/query/pixels", body, claims=claims)
    assert status == 200, data
    return data


def ids(d):
    return sorted(f["properties"]["pixel_id"] for f in d["footprints"]["features"])


def ring_centre(feature):
    ring = feature["geometry"]["coordinates"][0][:4]
    return sum(p[0] for p in ring) / 4, sum(p[1] for p in ring) / 4


@pytest.mark.parametrize("plot_id,granule,expected", [
    (1, "G1", [101, 102]),
    (1, "G2", [111]),          # same plot, other granule: only that granule's pixel
    (2, "G1", [201]),
    (3, "G1", [301, 302, 303]),
    (4, "G2", [401]),
    (4, "G1", []),             # plot D has no pixels on G1
])
def test_only_that_plots_pixels_on_that_granule(plot_id, granule, expected):
    d = px({"plot_id": plot_id, "granule_id": granule})
    assert ids(d) == expected
    assert d["pixel_count"] == len(expected)
    assert d["plot_id"] == plot_id and d["granule_id"] == granule
    assert d["gsd"] == 1.0 and d["raster_epsg"] == 32611 and d["truncated"] is False


def test_pixel_properties_match_the_database():
    d = px({"plot_id": 1, "granule_id": "G2"})
    (f,) = d["footprints"]["features"]
    p = f["properties"]
    assert p["pixel_id"] == 111 and p["shade_mask"] is True
    assert (p["glt_row"], p["glt_column"]) == (50, 60)
    assert p["lon"] == pytest.approx(-119.69992, abs=1e-5) and p["lat"] == pytest.approx(34.50010, abs=1e-5)


def test_single_pixel_is_a_gsd_square_centred_on_it():
    d = px({"plot_id": 2, "granule_id": "G1"})
    assert d["footprint_method"] == "centred"
    (f,) = d["footprints"]["features"]
    cx, cy = ring_centre(f)
    assert cx == pytest.approx(-119.69895, abs=1e-6) and cy == pytest.approx(34.50005, abs=1e-6)
    ring = f["geometry"]["coordinates"][0]
    # ~1 m wide: 1 m of longitude at 34.5 deg is ~1.09e-5 deg
    width_m = (max(p[0] for p in ring) - min(p[0] for p in ring)) * 111320 * math.cos(math.radians(34.5))
    assert width_m == pytest.approx(1.0, abs=0.05)


def test_pixels_in_one_line_fall_back_to_squares():
    # plot A on G1: both pixels on glt_row 10, so no line/sample fit is possible
    assert px({"plot_id": 1, "granule_id": "G1"})["footprint_method"] == "centred"


def test_raw_cells_are_centred_on_the_pixels():
    # plot C: rows 10,10,11 / columns 40,41,40 -> an exact fit
    d = px({"plot_id": 3, "granule_id": "G1"})
    assert d["footprint_method"] == "raw_cells"
    assert d["fit_p95_m"] == pytest.approx(0, abs=0.05)
    for f in d["footprints"]["features"]:
        cx, cy = ring_centre(f)
        assert cx == pytest.approx(f["properties"]["lon"], abs=2e-6)
        assert cy == pytest.approx(f["properties"]["lat"], abs=2e-6)


def test_centred_mode_can_be_forced(monkeypatch):
    from app import pixels
    monkeypatch.setattr(pixels, "FOOTPRINT_MODE", "centred")
    assert px({"plot_id": 3, "granule_id": "G1"})["footprint_method"] == "centred"


def test_unknown_granule_is_404():
    status, body, _ = call("/query/pixels", {"plot_id": 1, "granule_id": "nope"})
    assert status == 404


@pytest.mark.parametrize("body", [{"granule_id": "G1"}, {"plot_id": "x", "granule_id": "G1"},
                                  {"plot_id": 1}, {"plot_id": 1, "granule_id": "  "}])
def test_bad_requests_are_400(body):
    assert call("/query/pixels", body)[0] == 400


def test_invalid_json_is_400():
    assert call("/query/pixels", "{nope")[0] == 400


def test_staging_needs_admin():
    assert call("/query/pixels", {"schema": "staging", "plot_id": 5, "granule_id": "G3"})[0] == 403
    assert call("/query/pixels", {"schema": "staging", "plot_id": 5, "granule_id": "G3"}, claims=USER)[0] == 403


def test_staging_as_admin():
    d = px({"schema": "staging", "plot_id": 5, "granule_id": "G3"}, claims=ADMIN)
    assert ids(d) == [501, 502]


def test_production_cannot_see_staged_pixels():
    assert call("/query/pixels", {"plot_id": 5, "granule_id": "G3"})[0] == 404


def test_truncation_flag(monkeypatch):
    from app import pixels
    monkeypatch.setattr(pixels, "MAX_PIXELS", 2)
    d = px({"plot_id": 3, "granule_id": "G1"})
    assert d["truncated"] is True and d["pixel_count"] == 2


def test_server_error_is_reported(monkeypatch):
    from app import main as m

    def boom(*a, **k):
        raise RuntimeError("bad")
    monkeypatch.setattr(m, "handle_pixel_footprints", boom)
    status, body, _ = call("/query/pixels", {"plot_id": 1, "granule_id": "G1"})
    assert status == 500 and "bad" in body["error"]


def test_projection_failure_falls_back_to_metre_squares(monkeypatch):
    """If the granule's EPSG can't be used, footprints still come back, sized in metres."""
    import pyproj
    from app import pixels

    class Broken:
        @staticmethod
        def from_crs(*a, **k):
            raise pyproj.exceptions.CRSError("no such crs")
    monkeypatch.setattr(pyproj, "Transformer", Broken)
    d = px({"plot_id": 2, "granule_id": "G1"})
    assert d["footprint_method"] == "centred" and ids(d) == [201]
    cx, cy = ring_centre(d["footprints"]["features"][0])
    assert cx == pytest.approx(-119.69895, abs=1e-6)


def test_fit_rejects_implausible_steps():
    from app.pixels import _raw_cells
    # pixels ~100 m apart per step: not a sensor grid
    cells, p95 = _raw_cells([0, 100, 0], [0, 0, 100], [0, 0, 1], [0, 1, 0])
    assert cells is None
