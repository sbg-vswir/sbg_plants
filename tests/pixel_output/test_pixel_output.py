"""
ISOFIT output promotion: staging.output_pixel_rfl rows (scoped by child job_id)
-> production output_pixel_rfl, for a parent job that is complete or partial.

What must hold: exactly this job's rows move — values unchanged — and nothing
from other jobs; a re-run of a pixel replaces its old production values; output
for pixels not yet in production is refused as a whole; a failure leaves both
tables untouched; and the job status in DynamoDB matches what happened.
Runs as the isofit login, so missing grants fail here too.
"""
import json

import pytest

import fresh_db
from conftest import TABLE, ddb, main

SUPER = {"cognito:groups": "[superadmins]"}


def put(job_id, **attrs):
    ddb.put_item(TableName=TABLE, Item={"job_id": {"S": job_id}, **{k: {"S": v} for k, v in attrs.items()}})


def stage(job_id, pixel_id, rfl, unc=None):
    fresh_db.execute("INSERT INTO vswir_plants_staging.output_pixel_rfl VALUES (%s, %s, %s, %s)",
                     (pixel_id, job_id, rfl, unc or [x / 10 for x in rfl]))


def call(method, job_id="P", product="isofit", claims=SUPER, path=None):
    path = path or (f"/data_products/{product}/jobs/{job_id}" + ("/promote" if method == "POST" else ""))
    event = {"rawPath": path, "requestContext": {"http": {"method": method}},
             "pathParameters": {"product_key": product, "job_id": job_id} if job_id else None}
    if claims is not None:
        event["requestContext"]["authorizer"] = {"jwt": {"claims": claims}}
    resp = main.lambda_handler(event, None)
    return resp["statusCode"], json.loads(resp["body"])


def prod():
    return fresh_db.rows("SELECT pixel_id, reflectance, uncertainty_ref FROM vswir_plants.output_pixel_rfl ORDER BY 1")


def staged():
    return fresh_db.rows("SELECT pixel_id, job_id FROM vswir_plants_staging.output_pixel_rfl ORDER BY 1, 2")


def status_of(job_id):
    return ddb.get_item(TableName=TABLE, Key={"job_id": {"S": job_id}})["Item"]["status"]["S"]


@pytest.fixture
def job():
    """Parent P (complete) with children c1, c2; another parent Q with child q1."""
    put("P", status="complete")
    put("c1", parent_job_id="P")
    put("c2", parent_job_id="P")
    put("Q", status="complete")
    put("q1", parent_job_id="Q")
    stage("c1", 101, [0.1, 0.2, 0.3])
    stage("c1", 102, [0.4, 0.5, 0.6])
    stage("c2", 201, [0.7, 0.8, 0.9])
    stage("q1", 301, [0.11, 0.12, 0.13])


# --- promote -----------------------------------------------------------------------------------

def test_promotes_exactly_this_jobs_rows(job):
    status, body = call("POST")
    assert status == 200 and body["pixel_count"] == 3 and body["status"] == "promoted"
    assert prod() == [
        (101, pytest.approx([0.1, 0.2, 0.3]), pytest.approx([0.01, 0.02, 0.03])),
        (102, pytest.approx([0.4, 0.5, 0.6]), pytest.approx([0.04, 0.05, 0.06])),
        (201, pytest.approx([0.7, 0.8, 0.9]), pytest.approx([0.07, 0.08, 0.09])),
    ]
    assert staged() == [(301, "q1")]                      # job Q untouched
    assert status_of("P") == "promoted" and status_of("Q") == "complete"


def test_shows_in_the_reflectance_view(job):
    call("POST")
    rows = fresh_db.rows("SELECT pixel_id, granule_id, reflectance FROM vswir_plants.reflectance_view ORDER BY 1")
    assert [(r[0], r[1]) for r in rows] == [(101, "G1"), (102, "G1"), (201, "G1")]
    assert rows[0][2] == pytest.approx([0.1, 0.2, 0.3])


def test_rerun_replaces_old_values(job):
    call("POST")
    put("R", status="partial")
    put("r1", parent_job_id="R")
    stage("r1", 101, [0.9, 0.9, 0.9])
    assert call("POST", "R")[0] == 200
    assert prod()[0] == (101, pytest.approx([0.9, 0.9, 0.9]), pytest.approx([0.09, 0.09, 0.09]))
    assert len(prod()) == 3


def test_output_for_unpromoted_pixels_is_refused_whole(job):
    put("S", status="complete")
    put("s1", parent_job_id="S")
    stage("s1", 101, [0.5, 0.5, 0.5])
    stage("s1", 501, [0.5, 0.5, 0.5])                    # staged ingestion pixel, not in production yet
    status, body = call("POST", "S")
    assert status == 500 and "1 of 2 pixels are not in production yet" in body["message"]
    assert prod() == [] and len(staged()) == 6 and status_of("S") == "complete"


def test_job_with_no_output_rows(job):
    put("E", status="complete")
    put("e1", parent_job_id="E")
    assert call("POST", "E")[1]["pixel_count"] == 0


@pytest.mark.parametrize("state,code", [("promoted", 409), ("running", 409), ("failed", 409), ("deleted", 409)])
def test_only_complete_or_partial_jobs_promote(job, state, code):
    put("P", status=state)
    assert call("POST")[0] == code
    assert prod() == [] and len(staged()) == 4


def test_promote_refusals(job):
    assert call("POST", "nope")[0] == 404
    assert call("POST", product="magic")[0] == 400
    assert call("POST", job_id=None, path="/data_products/isofit/jobs//promote")[0] == 400
    put("lonely", status="complete")
    assert call("POST", "lonely")[0] == 400                # no child jobs


# --- delete ---------------------------------------------------------------------------------------

def test_delete_discards_only_this_jobs_rows(job):
    status, body = call("DELETE")
    assert status == 200 and body["rows_deleted"] == 3
    assert staged() == [(301, "q1")] and prod() == []
    assert status_of("P") == "deleted"


def test_delete_with_no_children(job):
    put("lonely", status="partial")
    assert call("DELETE", "lonely")[1]["rows_deleted"] == 0
    assert status_of("lonely") == "deleted"


def test_cannot_delete_after_promotion(job):
    call("POST")
    assert call("DELETE")[0] == 409


def test_delete_refusals(job):
    assert call("DELETE", "nope")[0] == 404
    assert call("DELETE", product="magic")[0] == 400
    assert call("DELETE", job_id=None, path="/data_products/isofit/jobs/")[0] == 400
    put("P", status="running")
    assert call("DELETE")[0] == 409 and len(staged()) == 4


def test_database_failure_on_delete(job, monkeypatch):
    from app import main as m

    def boom(*a):
        raise RuntimeError("db down")
    monkeypatch.setattr(m, "delete_staging", boom)
    assert call("DELETE")[0] == 500 and status_of("P") == "complete"


# --- product list and auth -----------------------------------------------------------------------------

def test_product_list():
    assert call("GET", job_id=None, path="/data_products/") == (200, {"products": [{"key": "isofit", "label": "ISOFIT Reflectance"}]})


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_superadmins_only(job, method):
    path = "/data_products" if method == "GET" else None
    assert call(method, claims={"cognito:groups": "[admins]"}, path=path)[0] == 403
    assert call(method, claims=None, path=path)[0] == 403
    assert call(method, claims="garbage", path=path)[0] == 401
    assert prod() == [] and len(staged()) == 4


def test_unknown_route():
    assert call("PUT", path="/data_products/isofit")[0] == 404


def test_unknown_product_in_helpers():
    from app.promote import delete_staging, promote
    for fn in (promote, delete_staging):
        with pytest.raises(ValueError):
            fn(None, "magic", "P", [])
