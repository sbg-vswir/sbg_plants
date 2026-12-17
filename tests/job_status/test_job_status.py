"""
Job status: the spectra-download poll (GET /job_status/{id}) and the ISOFIT
data-product monitor (summary / pixels / job list, superadmins only).

The summary decides what admins see and what gets promoted, so the status
arithmetic is checked exactly: counts, pixels done/remaining, failed pixel ids,
reconciliation against AWS Batch (faked), and the parent status written back.
"""
import json

import pytest

from conftest import TABLE, ddb, main
from app.routes import isofit
from app.services import batch as batch_svc

SUPER = {"cognito:groups": "[superadmins]"}


def put(job_id, **attrs):
    item = {"job_id": {"S": job_id}}
    for k, v in attrs.items():
        item[k] = {"N": str(v)} if isinstance(v, int) else {"S": v if isinstance(v, str) else json.dumps(v)}
    ddb.put_item(TableName=TABLE, Item=item)


def child(job_id, status, pixels, processed=0, attempt=1, batch_job=None, parent="P", **extra):
    put(job_id, parent_job_id=parent, status=status, pixel_count=len(pixels), pixels_processed=processed,
        attempt_number=attempt, pixel_ids=pixels, **({"batch_job_id": batch_job} if batch_job else {}), **extra)


def call(path, job_id=None, mode=None, claims=SUPER, qs=None):
    event = {"rawPath": path, "pathParameters": {"job_id": job_id} if job_id else None,
             "queryStringParameters": {**({"mode": mode} if mode else {}), **(qs or {})} or None}
    if claims is not None:
        event["requestContext"] = {"authorizer": {"jwt": {"claims": claims}}}
    resp = main.lambda_handler(event, None)
    return resp["statusCode"], json.loads(resp["body"])


def stored_status(job_id):
    return ddb.get_item(TableName=TABLE, Key={"job_id": {"S": job_id}})["Item"]["status"]["S"]


@pytest.fixture
def batch(monkeypatch):
    """Fake AWS Batch: {batch_job_id: BATCH_STATUS}; records describe_jobs calls."""
    state = {"jobs": {}, "calls": []}

    def describe_jobs(jobs):
        state["calls"].append(list(jobs))
        return {"jobs": [{"jobId": j, "status": state["jobs"][j]} for j in jobs if j in state["jobs"]]}
    monkeypatch.setattr(batch_svc.batch, "describe_jobs", describe_jobs)
    return state


# --- single job poll (spectra download) ---------------------------------------------------------

def test_single_job():
    put("j1", status="complete", rows_processed=1234, presigned_url="https://s3/x.csv")
    status, body = call("/job_status/j1", "j1")
    assert (status, body) == (200, {"job_id": "j1", "status": "complete", "rows_processed": 1234,
                                    "presigned_url": "https://s3/x.csv"})


def test_single_job_still_running():
    put("j1", status="running")
    assert call("/job_status/j1", "j1")[1] == {"job_id": "j1", "status": "running", "rows_processed": 0,
                                               "presigned_url": None}


def test_unknown_job_and_missing_id():
    assert call("/job_status/nope", "nope")[0] == 404
    assert call("/job_status")[0] == 400


# --- auth on the ISOFIT routes ------------------------------------------------------------------

@pytest.mark.parametrize("path,mode", [("/job_status/P", "summary"), ("/job_status/P", "pixels"),
                                       ("/data_product_jobs", None)])
@pytest.mark.parametrize("claims", [None, {"cognito:groups": "[admins]"}, {"cognito:groups": "[users]"}])
def test_isofit_routes_are_superadmin_only(path, mode, claims):
    assert call(path, "P" if "job_status" in path else None, mode, claims=claims)[0] == 403


# --- summary ---------------------------------------------------------------------------------------

def test_summary_counts_pixels_and_failures(batch):
    put("P", status="running", job_type="isofit_parent", created_at="2026-12-01")
    child("c1", "complete", [1, 2, 3], processed=3)
    child("c2", "failed", [4, 5], processed=1, attempt=2)
    child("c3", "submitted", [6], processed=0)
    status, body = call("/job_status/P", "P", "summary")
    assert status == 200
    assert body == {
        "parent_job_id": "P", "total_batches": 3,
        "statuses": {"complete": 1, "failed": 1, "submitted": 1},
        "total_pixels_processed": 4, "total_pixels_remaining": 2,
        "restart_required": True, "restarted_jobs": ["c2"],
        "failed_jobs_pixel_ids": [4, 5], "parent_status": "submitted",
    }
    assert stored_status("P") == "submitted"
    assert batch["calls"] == []                      # nothing in flight, Batch not asked


def test_summary_corrects_jobs_batch_already_finished(batch):
    put("P", status="running")
    child("c1", "running", [1, 2], processed=1, batch_job="b1")   # Batch says it succeeded
    child("c2", "inverting", [3], batch_job="b2")                 # Batch says it failed
    child("c3", "running", [4], batch_job="b3")                   # still running in Batch
    child("c4", "running", [5])                                   # no Batch id yet: left alone
    batch["jobs"] = {"b1": "SUCCEEDED", "b2": "FAILED", "b3": "RUNNING"}
    _, body = call("/job_status/P", "P", "summary")
    assert body["statuses"] == {"complete": 1, "failed": 1, "running": 2}
    assert body["total_pixels_processed"] == 2 and body["total_pixels_remaining"] == 3
    assert body["failed_jobs_pixel_ids"] == [3]
    assert body["parent_status"] == "running"
    assert (stored_status("c1"), stored_status("c2"), stored_status("c3")) == ("complete", "failed", "running")


def test_batch_lookups_go_in_hundreds(batch):
    put("P", status="running")
    for i in range(205):
        child(f"c{i}", "running", [i], batch_job=f"b{i}")
        batch["jobs"][f"b{i}"] = "SUCCEEDED"
    _, body = call("/job_status/P", "P", "summary")
    assert sorted(len(c) for c in batch["calls"]) == [5, 100, 100]
    assert body["statuses"] == {"complete": 205} and body["parent_status"] == "complete"
    assert body["total_pixels_remaining"] == 0 and body["total_pixels_processed"] == 205


@pytest.mark.parametrize("children,expected", [
    ([], "unknown"),
    (["complete", "complete"], "complete"),
    (["failed"], "failed"),
    (["complete", "failed"], "partial"),
    (["complete", "running"], "running"),
    (["inverting", "submitted"], "running"),
    (["submitted", "complete"], "submitted"),
    (["queued"], "unknown"),
])
def test_parent_status_rules(batch, children, expected):
    put("P", status="submitted")
    for i, s in enumerate(children):
        child(f"c{i}", s, [i])
    assert call("/job_status/P", "P", "summary")[1]["parent_status"] == expected
    assert stored_status("P") == expected


@pytest.mark.parametrize("final", ["promoted", "deleted"])
def test_promoted_or_deleted_parent_is_never_overwritten(batch, final):
    put("P", status=final)
    child("c1", "failed", [1])
    assert call("/job_status/P", "P", "summary")[1]["parent_status"] == final
    assert stored_status("P") == final


def test_summary_without_parent_record(batch):
    child("c1", "complete", [1], processed=1)
    assert call("/job_status/P", "P", "summary")[1]["parent_status"] == "complete"


def test_unreadable_failed_pixel_ids_are_skipped(batch):
    put("P", status="running")
    put("c1", parent_job_id="P", status="failed", pixel_ids="not json")
    put("c2", parent_job_id="P", status="failed")
    assert call("/job_status/P", "P", "summary")[1]["failed_jobs_pixel_ids"] == []


def test_summary_pages_through_many_children(batch):
    put("P", status="running")
    big = list(range(3000))                       # ~12 KB per item: several DynamoDB query pages
    for i in range(150):
        child(f"c{i}", "complete", big, processed=3000)
    body = call("/job_status/P", "P", "summary")[1]
    assert body["total_batches"] == 150 and body["total_pixels_processed"] == 450_000


# --- pixels by sensor -------------------------------------------------------------------------------------

def test_pixels_grouped_by_calibration():
    child("c1", "complete", [1, 2], campaign_name="SHIFT", sensor_name="AVIRIS-NG", sensor_date="2022-01-01")
    child("c2", "complete", [3], campaign_name="SHIFT", sensor_name="AVIRIS-NG", sensor_date="2022-01-01")
    child("c3", "complete", [9], campaign_name="SHIFT", sensor_name="AVIRIS-NG", sensor_date="2023-01-01")
    child("c4", "complete", [7], campaign_name="SHIFT", sensor_name="AVIRIS-NG")          # pre sensor_date
    child("c5", "complete", [8], campaign_name="SHIFT")                                    # no sensor: skipped
    put("c6", parent_job_id="P", campaign_name="SHIFT", sensor_name="AVIRIS-NG", pixel_ids="{bad")
    status, body = call("/job_status/P", "P", "pixels")
    by = {k: sorted(v) for k, v in body["pixels_by_sensor"].items()}
    assert by == {"SHIFT|AVIRIS-NG|2022-01-01": [1, 2, 3], "SHIFT|AVIRIS-NG|2023-01-01": [9],
                  "SHIFT|AVIRIS-NG": [7]}


# --- job list ---------------------------------------------------------------------------------------------

def test_list_newest_first_with_limit():
    for d in ("2026-12-01", "2026-12-03", "2026-12-02"):
        put(f"p{d}", job_type="isofit_parent", created_at=d, status="complete", submitted_by="me")
    put("other", job_type="pixel_output", created_at="2026-12-09", status="complete")
    status, body = call("/data_product_jobs/", qs={"limit": "2"})
    assert status == 200
    assert [j["job_id"] for j in body["jobs"]] == ["p2026-12-03", "p2026-12-02"]
    assert body["jobs"][0] == {"job_id": "p2026-12-03", "status": "complete", "submitted_by": "me",
                               "created_at": "2026-12-03"}
    assert [j["job_id"] for j in call("/data_product_jobs", qs={"job_type": "pixel_output"})[1]["jobs"]] == ["other"]


def test_list_limit_capped_at_50():
    for i in range(60):
        put(f"p{i:02d}", job_type="isofit_parent", created_at=f"2026-12-01T00:{i:02d}")
    assert len(call("/data_product_jobs", qs={"limit": "500"})[1]["jobs"]) == 50
    assert len(call("/data_product_jobs")[1]["jobs"]) == 5


@pytest.mark.parametrize("limit", ["abc", "0", "-3", "2.5"])
def test_bad_limit_is_400(limit):
    status, body = call("/data_product_jobs", qs={"limit": limit})
    assert status == 400 and "limit" in body["message"]


def test_malformed_authorizer_is_500_not_a_crash():
    resp = main.lambda_handler({"rawPath": "/data_product_jobs", "requestContext": {"authorizer": "garbage"}}, None)
    assert resp["statusCode"] == 500
