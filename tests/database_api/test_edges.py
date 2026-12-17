"""
Error paths and less-used output formats.
"""
import base64
import io
import json
import math

import pandas as pd
import pytest

from db_api_env import call


# --- auth -------------------------------------------------------------------

def test_handle_error_maps_exception_types():
    from app.auth import handle_error
    assert handle_error(PermissionError("x"))["statusCode"] == 403
    assert handle_error(ValueError("x"))["statusCode"] == 400
    assert handle_error(RuntimeError("x"))["statusCode"] == 500


# --- db connection failure ----------------------------------------------------

def test_connection_failure_raises(monkeypatch):
    from app import db
    monkeypatch.setattr(db, "DB_HOST", "no-such-host.invalid")
    with pytest.raises(Exception):
        db.get_connection()


# --- JSON safety: NaN / Inf never reach the client as invalid JSON -----------

def test_json_safe():
    from app.main import _json_safe
    assert _json_safe(float("nan")) is None
    assert _json_safe(float("inf")) is None
    assert _json_safe(pd.Timestamp("2022-03-01").date()) == "2022-03-01"


# --- linked query internals that the endpoint reaches only in some formats ----

def test_linked_query_geoparquet_plots():
    status, d, _ = call("/query", {"limit": 100, "format": "geoparquet"})
    assert status == 200
    df = pd.read_parquet(io.BytesIO(base64.b64decode(d["plots_geoparquet"])))
    assert sorted(df["plot_name"]) == ["A", "A", "B", "C", "D"]


def test_linked_query_other_format_returns_plain_records():
    status, d, _ = call("/query", {"limit": 100, "format": "csv"})
    assert status == 200
    assert sorted(p["plot_name"] for p in d["plots"]) == ["A", "A", "B", "C", "D"]


def test_fetchers_with_no_plots_return_empty():
    from app import orchestration as o
    assert o._fetch_plots([], "json", "vswir_plants") == {}
    assert o._fetch_traits([], {}, "vswir_plants") == []
    assert o._fetch_granules([], {}, "vswir_plants") == []


def test_granule_filters_with_only_empty_values_filter_nothing():
    status, d, _ = call("/query", {"limit": 100, "granule_filters": {"cloud_type": []}})
    assert status == 200 and d["total_plots"] == 4


def test_plots_fall_back_to_wkt_when_postgis_read_fails(monkeypatch):
    """If geopandas can't read the geometry column, plots are still returned."""
    from app import orchestration as o

    def fail(*a, **k):
        raise ValueError("no crs")
    monkeypatch.setattr(o.gpd, "read_postgis", fail)
    original = o.pd.read_sql
    monkeypatch.setattr(o.pd, "read_sql",
                        lambda sql, conn, params=None: original(sql.replace("SELECT *", "SELECT *, ST_AsText(geom) AS geom_wkt"), conn, params=params)
                        .drop(columns=["geom"]).rename(columns={"geom_wkt": "geom"}) if "plot_shape_view" in sql and "SELECT *" in sql
                        else original(sql, conn, params=params))
    out = o._fetch_plots([3], "geoparquet", "vswir_plants")
    df = pd.read_parquet(io.BytesIO(base64.b64decode(out["plots_geoparquet"])))
    assert list(df["plot_name"]) == ["C"]
    out = o._fetch_plots([3], "geojson", "vswir_plants")
    assert out["plots_geojson"]["features"][0]["geometry"]["type"] == "Polygon"


# --- query.py -----------------------------------------------------------------

def test_build_query_rejects_unknown_view():
    from app.query import build_query
    with pytest.raises(ValueError):
        build_query("pg_shadow", "*")


def test_empty_geo_result_is_404_not_a_crash():
    status, _, _ = call("/query/plot_shape_view", {"filters": {"plot_name": "nope"}})
    assert status == 404


def test_select_given_as_a_number_is_rejected():
    status, d, _ = call("/query/trait_view", {"select": 5})
    assert status == 400


def test_geojson_from_wkt_strings():
    from app.main import _format_response
    df = pd.DataFrame({"plot_name": ["X"], "geom": ["POINT (1 2)"]})
    out = json.loads(_format_response(df, "plot_shape_view", "geojson")["body"])
    assert out["features"][0]["geometry"] == {"type": "Point", "coordinates": [1.0, 2.0]}


# --- fallbacks only reached on specific library behaviour ---------------------

def test_array_filter_with_no_ids_adds_nothing():
    from app.filter_utils import _build_array_in_clause
    clauses, params = [], []
    _build_array_in_clause("plot_id", [], clauses, params)
    assert clauses == [] and params == []


def test_execute_query_falls_back_when_geopandas_rejects_empty_result(monkeypatch):
    from app import query

    def empty_geo(*a, **k):
        raise ValueError("cannot infer CRS from empty result")
    monkeypatch.setattr(query.gpd, "read_postgis", empty_geo)
    sql, params = query.build_query("plot_shape_view", "plot_name", filters={"plot_name": "C"})
    df = query.execute_query("plot_shape_view", sql, params)
    assert list(df["plot_name"]) == ["C"]


def test_build_query_accepts_a_single_where_param(monkeypatch):
    from app import query
    monkeypatch.setattr(query, "build_where_clause", lambda v, f: (" WHERE plot_id = %s", 3))
    sql, params = query.build_query("plot_shape_view", "*", filters={"plot_id": 3})
    assert params == [3]


def test_plain_record_dates_are_iso_strings(monkeypatch):
    import datetime
    from app import orchestration as o
    monkeypatch.setattr(o.gpd, "read_postgis",
                        lambda *a, **k: pd.DataFrame({"plot_id": [1], "when": [datetime.date(2022, 3, 1)]}))
    assert o._fetch_plots([1], "csv", "vswir_plants") == {"plots": [{"plot_id": 1, "when": "2022-03-01"}]}


def test_granules_without_id_arrays_are_passed_through(monkeypatch):
    from app import orchestration as o
    monkeypatch.setattr(o.pd, "read_sql", lambda *a, **k: pd.DataFrame({"granule_id": ["G1"]}))
    assert o._fetch_granules([1], {}, "vswir_plants") == [{"granule_id": "G1"}]
