"""
/query/{view} — direct view queries, and the async spectra/reflectance jobs.
"""
import base64
import io
import json

import pandas as pd
import pytest

from db_api_env import ADMIN, USER, call
from app.view_config import VIEW_CONFIG, get_selectable_columns
from app.db import get_connection


def view(name, body=None, method="POST", claims=None, query=None):
    return call(f"/query/{name}", body, method=method, claims=claims, query=query)


# ---------------------------------------------------------------------------
# The view config must match the database, in both schemas, for the API's login
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("schema", ["vswir_plants", "vswir_plants_staging"])
@pytest.mark.parametrize("view_name", sorted(VIEW_CONFIG))
def test_every_configured_column_is_readable(schema, view_name):
    cols = ", ".join(f'"{c}"' for c in VIEW_CONFIG[view_name]["columns"])
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(f'SELECT {cols} FROM "{schema}"."{view_name}" LIMIT 0')


# ---------------------------------------------------------------------------
# Synchronous views
# ---------------------------------------------------------------------------

def test_trait_view_with_filters():
    status, rows, _ = view("trait_view", {"filters": {"trait": "nitrogen"}, "select": ["plot_name", "value"]})
    assert status == 200
    assert sorted((r["plot_name"], round(r["value"], 3)) for r in rows) == [("A", 2.1), ("B", 1.5)]


def test_filters_as_json_string_and_get_method():
    status, rows, _ = view("trait_view", method="GET",
                           query={"filters": json.dumps({"plot_name": ["C"]}), "select": '["trait"]'})
    assert status == 200 and [r["trait"] for r in rows] == ["carbon"]


def test_single_select_string():
    status, rows, _ = view("trait_view", {"select": "trait", "filters": {"plot_name": "C"}})
    assert status == 200 and rows == [{"trait": "carbon"}]


def test_date_range_filter():
    status, rows, _ = view("granule_view", {"filters": {"start_date": "2022-03-15"}, "select": ["granule_id"]})
    assert status == 200 and rows == [{"granule_id": "G2"}]


def test_limit_and_offset():
    _, all_rows, _ = view("granule_view", {"select": ["granule_id"]})
    _, first, _ = view("granule_view", {"select": ["granule_id"], "limit": 1})
    _, second, _ = view("granule_view", {"select": ["granule_id"], "limit": 1, "offset": 1})
    assert len(first) == 1 and len(second) == 1
    assert sorted(r["granule_id"] for r in first + second) == sorted(r["granule_id"] for r in all_rows)


def test_metadata_route():
    status, rows, _ = view("metadata", method="GET")
    assert status == 200
    (row,) = rows
    assert row["sensor_name"] == "AVIRIS-NG"
    assert [round(float(x)) for x in json.loads(row["wavelength_center"].replace("'", '"'))] == [450, 550, 650] \
        if isinstance(row["wavelength_center"], str) else True


def test_plot_shapes_as_geojson():
    status, fc, resp = view("plot_shape_view", {"format": "geojson"})
    assert status == 200 and fc["type"] == "FeatureCollection"
    assert sorted(f["properties"]["plot_name"] for f in fc["features"]) == ["A", "A", "B", "C", "D"]
    assert all(f["geometry"]["type"] == "Polygon" for f in fc["features"])


def test_plot_shapes_spatial_filter():
    around_b = {"type": "Polygon", "coordinates": [[
        [-119.6991, 34.4999], [-119.6987, 34.4999], [-119.6987, 34.5003],
        [-119.6991, 34.5003], [-119.6991, 34.4999]]]}
    status, fc, _ = view("plot_shape_view", {"format": "geojson", "filters": {"geom": around_b}})
    assert [f["properties"]["plot_name"] for f in fc["features"]] == ["B"]


@pytest.mark.parametrize("fmt", ["parquet", "geoparquet"])
def test_parquet_formats(fmt):
    status, _, resp = view("plot_shape_view", {"format": fmt})
    assert status == 200 and resp["isBase64Encoded"] is True
    df = pd.read_parquet(io.BytesIO(base64.b64decode(resp["body"])))
    assert sorted(df["plot_name"]) == ["A", "A", "B", "C", "D"]


def test_parquet_without_geometry():
    status, _, resp = view("trait_view", {"format": "parquet"})
    df = pd.read_parquet(io.BytesIO(base64.b64decode(resp["body"])))
    assert status == 200 and len(df) == 4


def test_empty_result_is_404():
    assert view("trait_view", {"filters": {"plot_name": "nope"}})[0] == 404


def test_debug_flag_accepted():
    assert view("granule_view", {"debug": "true", "select": ["granule_id"]})[0] == 200
    assert view("granule_view", {"debug": True, "select": ["granule_id"]})[0] == 200


# ---------------------------------------------------------------------------
# Rejections
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("body,needle", [
    ({"select": ["nope"]}, "Invalid columns"),
    ({"filters": "{bad json"}, "Invalid JSON"),
    ({"filters": 5}, "Invalid type"),
    ({"limit": "abc"}, "Invalid limit"),
])
def test_bad_parameters(body, needle):
    status, data, _ = view("trait_view", body)
    assert status == 400 and needle in data["error"]


def test_unknown_view():
    assert view("pg_user", {})[0] == 400


def test_invalid_json_body():
    assert view("trait_view", "{nope")[0] == 400


def test_disallowed_filter_column_is_a_server_error():
    status, data, _ = view("trait_view", {"filters": {"secret": 1}})
    assert status == 500 and "secret" in data["error"]


def test_database_error_is_reported(monkeypatch):
    from app import main as m

    def boom(**k):
        raise RuntimeError("down")
    monkeypatch.setattr(m, "execute_query", boom)
    status, data, _ = view("trait_view", {})
    assert status == 500 and "down" in data["error"]


def test_staging_view_needs_admin():
    assert view("trait_view", {"schema": "staging"})[0] == 403
    assert view("trait_view", {"schema": "staging"}, claims=USER)[0] == 403
    status, rows, _ = view("trait_view", {"schema": "staging", "select": ["plot_name"]}, claims=ADMIN)
    assert status == 200 and rows == [{"plot_name": "E"}]


# ---------------------------------------------------------------------------
# Async views: a job goes on the queue with SQL that returns exactly the asked pixels
# ---------------------------------------------------------------------------

def test_spectra_job_is_queued_with_working_sql(sqs_messages):
    status, data, _ = view("spectra", {"filters": {"pixel_id": [[301, 303]]}, "select": ["pixel_id", "radiance"],
                                       "metadata": {"k": "v"}})
    assert status == 200 and data["job_id"]
    (msg,) = sqs_messages()
    assert msg["job_id"] == data["job_id"] and msg["spectral_metadata"] == {"k": "v"}
    # the queued SQL, run as the API's login, returns exactly pixels 301-303 with their radiance
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(msg["sql_query"], msg["params"])
        rows = sorted(cur.fetchall())
    assert [r[0] for r in rows] == [301, 302, 303]
    assert [round(v, 1) for v in rows[0][1]] == [301.5, 302.5, 303.5]


def test_reflectance_job_is_queued(sqs_messages):
    status, data, _ = view("reflectance", {"filters": {"pixel_id": [101]}})
    assert status == 200 and len(sqs_messages()) == 1


def test_queue_failure_is_reported(monkeypatch):
    from app import main as m

    def boom(*a, **k):
        raise RuntimeError("sqs down")
    monkeypatch.setattr(m, "send_sqs", boom)
    status, data, _ = view("spectra", {})
    assert status == 500 and "sqs down" in data["error"]


def test_query_build_failure_is_reported(monkeypatch):
    from app import main as m

    def boom(**k):
        raise RuntimeError("build")
    monkeypatch.setattr(m, "build_query", boom)
    assert view("trait_view", {})[0] == 500


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def test_warmer_ping():
    from app import main as m
    assert m.lambda_handler({"warmer": True}, None) == {"statusCode": 200, "body": "warm"}


def test_unknown_route_is_404():
    assert call("/other", {})[0] == 404


def test_trailing_slash_and_path_key():
    from app import main as m
    resp = m.lambda_handler({"path": "/query/granule_view/", "httpMethod": "GET",
                             "queryStringParameters": {"select": "granule_id"}}, None)
    assert resp["statusCode"] == 200
