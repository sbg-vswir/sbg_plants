"""
Ingest trigger: the superadmin API for ingestion batches — upload URLs, submit
(starts QAQC), list/get, replace a file, recheck, delete.

What must hold: a batch can't be changed or deleted while QAQC is running or
after promotion; replacing a file blocks promotion until a recheck passes and
drops the now-stale staged rows; delete removes the staged rows, every S3 file
of that batch and the record, and nothing of other batches.
"""
import json

import boto3
import pytest

from conftest import BUCKET, TABLE, main
import fresh_db

SLOTS = {"campaign_metadata": ".csv", "wavelengths": ".csv", "granule_metadata": ".csv",
         "plots": ".geojson", "traits": ".csv", "spectra": ".csv", "doi": ".csv"}
SUPER = {"cognito:groups": "[superadmins]", "cognito:username": "evan"}


def call(method, path, body=None, path_params=None, claims=SUPER):
    event = {"rawPath": path, "requestContext": {"http": {"method": method}}}
    if claims is not None:
        event["requestContext"]["authorizer"] = {"jwt": {"claims": claims}}
    if body is not None:
        event["body"] = body if isinstance(body, str) else json.dumps(body)
    if path_params:
        event["pathParameters"] = path_params
    resp = main.lambda_handler(event, None)
    return resp["statusCode"], json.loads(resp["body"])


def put_batch(batch_id, status, created_at="2026-12-01T00:00:00", **extra):
    item = {"job_id": {"S": batch_id}, "job_type": {"S": "ingestion_batch"}, "status": {"S": status},
            "created_at": {"S": created_at}}
    item.update(extra)
    boto3.client("dynamodb", region_name="us-west-2").put_item(TableName=TABLE, Item=item)


def record(batch_id):
    item = boto3.client("dynamodb", region_name="us-west-2").get_item(
        TableName=TABLE, Key={"job_id": {"S": batch_id}}).get("Item")
    return item


def status_of(batch_id):
    return record(batch_id)["status"]["S"]


def staged_rows(batch_id):
    return sum(fresh_db.rows(f"SELECT count(*) FROM vswir_plants_staging.{t} WHERE batch_id = %s", (batch_id,))[0][0]
               for t in ("pixel", "plot", "granule", "leaf_traits", "doi", "extracted_spectra"))


def s3_keys(prefix="ingestion/"):
    r = boto3.client("s3", region_name="us-west-2").list_objects_v2(Bucket=BUCKET, Prefix=prefix)
    return sorted(o["Key"] for o in r.get("Contents", []))


def put_file(key):
    boto3.client("s3", region_name="us-west-2").put_object(Bucket=BUCKET, Key=key, Body=b"x")


# --- config and upload URLs ----------------------------------------------------------

def test_config_is_the_bundle_config():
    assert call("GET", "/ingest/config") == (200, {"file_slots": SLOTS})


def test_upload_urls_one_per_slot_under_the_batch_prefix():
    status, body = call("POST", "/ingest/upload-urls")
    assert status == 200
    b = body["batch_id"]
    assert set(body["upload_urls"]) == set(SLOTS)
    for slot, url in body["upload_urls"].items():
        assert f"ingestion/{b}/raw/{slot}{SLOTS[slot]}" in url


# --- submit ---------------------------------------------------------------------------

def test_submit_creates_pending_record_and_starts_qaqc(qaqc_calls):
    status, body = call("POST", "/ingest", {"batch_id": "b1", "name": "  NEON 2022 ", "files": ["traits", "doi"]})
    assert status == 202
    assert body["name"] == "NEON 2022" and body["uploaded_by"] == "evan"
    r = record("b1")
    assert r["status"]["S"] == "PENDING" and r["job_type"]["S"] == "ingestion_batch"
    assert sorted(r["files"]["SS"]) == ["doi", "traits"]
    assert qaqc_calls == [{"FunctionName": "test-qaqc", "InvocationType": "Event", "Payload": {"batch_id": "b1"}}]


def test_submit_without_files_list_means_every_slot():
    assert call("POST", "/ingest", {"batch_id": "b1", "name": "x"})[0] == 202
    assert sorted(record("b1")["files"]["SS"]) == sorted(SLOTS)


def test_submit_ignores_unknown_slots():
    assert call("POST", "/ingest", {"batch_id": "b1", "name": "x", "files": ["traits", "evil"]})[0] == 202
    assert record("b1")["files"]["SS"] == ["traits"]


@pytest.mark.parametrize("body,needle", [
    ({"name": "x"}, "batch_id"),
    ({"batch_id": "b1", "name": "  "}, "name"),
    ({"batch_id": "b1"}, "name"),
    ({"batch_id": "b1", "name": "x", "files": ["evil"]}, "at least one"),
    ("{not json", "Invalid JSON"),
])
def test_submit_rejects_bad_requests(body, needle, qaqc_calls):
    status, out = call("POST", "/ingest", body)
    assert status == 400 and needle in out["message"]
    assert qaqc_calls == []


def test_submit_failure_is_500(monkeypatch):
    from app import main as m

    def boom(*a):
        raise RuntimeError("ddb down")
    monkeypatch.setattr(m, "create_batch_record", boom)
    assert call("POST", "/ingest", {"batch_id": "b1", "name": "x"})[0] == 500


# --- list and get -------------------------------------------------------------------------

def test_list_is_newest_first_and_only_ingestion_batches():
    put_batch("old", "QAQC_PASS", "2026-01-01T00:00:00")
    put_batch("new", "QAQC_FAIL", "2026-06-01T00:00:00")
    boto3.client("dynamodb", region_name="us-west-2").put_item(TableName=TABLE, Item={
        "job_id": {"S": "spectra-job"}, "job_type": {"S": "isofit_parent"}, "created_at": {"S": "2026-07-01"}})
    status, body = call("GET", "/ingest")
    assert status == 200 and [b["job_id"] for b in body] == ["new", "old"]


def test_get_batch_with_report_link():
    put_batch("b1", "QAQC_FAIL", qaqc_report_s3_key={"S": "ingestion/b1/qaqc_report.json"},
              error_count={"N": "3"}, ok={"BOOL": True}, files={"SS": ["traits"]},
              summary={"M": {"n": {"N": "2"}}}, nothing={"NULL": True})
    status, body = call("GET", "/ingest/b1", path_params={"batch_id": "b1"})
    assert status == 200
    assert "ingestion/b1/qaqc_report.json" in body["qaqc_report_presigned_url"]
    assert body["error_count"] == 3.0 and body["ok"] is True and body["files"] == ["traits"]
    assert body["summary"] == {"n": 2.0} and body["nothing"] is None


def test_get_batch_report_link_failure_still_returns_batch(monkeypatch):
    from app import main as m

    def boom(k):
        raise RuntimeError("s3")
    monkeypatch.setattr(m, "get_qaqc_report_presigned_url", boom)
    put_batch("b1", "QAQC_FAIL", qaqc_report_s3_key={"S": "k"})
    status, body = call("GET", "/ingest/b1", path_params={"batch_id": "b1"})
    assert status == 200 and "qaqc_report_presigned_url" not in body


def test_get_unknown_batch():
    assert call("GET", "/ingest/zz", path_params={"batch_id": "zz"})[0] == 404


# --- replace a file -------------------------------------------------------------------------

def test_replacing_a_file_blocks_promotion_and_drops_staged_rows():
    put_batch("batch-1", "QAQC_PASS")
    assert staged_rows("batch-1") > 0
    status, body = call("GET", "/ingest/batch-1/file/traits/upload-url",
                        path_params={"batch_id": "batch-1", "slot": "traits"})
    assert status == 200 and "ingestion/batch-1/raw/traits.csv" in body["upload_url"]
    assert status_of("batch-1") == "FILES_CHANGED"     # promotion only takes QAQC_PASS
    assert staged_rows("batch-1") == 0


def test_replacing_again_keeps_files_changed():
    put_batch("b1", "FILES_CHANGED")
    assert call("GET", "/x", path_params={"batch_id": "b1", "slot": "doi"})[0] == 200
    assert status_of("b1") == "FILES_CHANGED"


@pytest.mark.parametrize("st", ["PENDING", "QAQC_RUNNING", "PROMOTED"])
def test_no_replacing_while_checking_or_after_promotion(st):
    put_batch("batch-1", st)
    status, _ = call("GET", "/x", path_params={"batch_id": "batch-1", "slot": "traits"})
    assert status == 409 and status_of("batch-1") == st
    assert staged_rows("batch-1") > 0


def test_replace_unknown_slot():
    put_batch("b1", "QAQC_FAIL")
    status, body = call("GET", "/x", path_params={"batch_id": "b1", "slot": "evil"})
    assert status == 400 and "evil" in body["message"]
    assert status_of("b1") == "QAQC_FAIL"


def test_replace_unknown_batch():
    assert call("GET", "/x", path_params={"batch_id": "zz", "slot": "doi"})[0] == 404


def test_replace_when_status_changed_meanwhile(monkeypatch):
    """Promotion landed between our read and our write: refuse, don't clobber."""
    from app import main as m
    put_batch("b1", "QAQC_PASS")
    real_get = m.get_batch

    def get_then_promote(b):
        out = real_get(b)
        put_batch("b1", "PROMOTED")
        return out
    monkeypatch.setattr(m, "get_batch", get_then_promote)
    status, _ = call("GET", "/x", path_params={"batch_id": "b1", "slot": "doi"})
    assert status == 409 and status_of("b1") == "PROMOTED"


def test_replace_url_failure(monkeypatch):
    from app import main as m

    def boom(*a):
        raise RuntimeError("s3")
    monkeypatch.setattr(m, "get_replace_url", boom)
    put_batch("b1", "QAQC_FAIL")
    assert call("GET", "/x", path_params={"batch_id": "b1", "slot": "doi"})[0] == 500
    assert status_of("b1") == "QAQC_FAIL"


def test_replace_purge_failure_is_500(monkeypatch):
    from app import store

    def boom(b):
        raise RuntimeError("db down")
    monkeypatch.setattr(store, "purge_staging", boom)
    put_batch("b1", "QAQC_FAIL")
    assert call("GET", "/x", path_params={"batch_id": "b1", "slot": "doi"})[0] == 500


# --- recheck ---------------------------------------------------------------------------------

@pytest.mark.parametrize("st", ["QAQC_FAIL", "QAQC_PASS", "REJECTED", "FILES_CHANGED"])
def test_recheck_resets_and_starts_qaqc(st, qaqc_calls):
    put_batch("batch-1", st)
    status, _ = call("POST", "/ingest/batch-1/recheck", path_params={"batch_id": "batch-1"})
    assert status == 202
    assert status_of("batch-1") == "PENDING" and staged_rows("batch-1") == 0
    assert [c["Payload"] for c in qaqc_calls] == [{"batch_id": "batch-1"}]


@pytest.mark.parametrize("st", ["PENDING", "QAQC_RUNNING", "PROMOTED"])
def test_no_recheck_while_checking_or_after_promotion(st, qaqc_calls):
    put_batch("b1", st)
    assert call("POST", "/ingest/b1/recheck", path_params={"batch_id": "b1"})[0] == 409
    assert qaqc_calls == [] and status_of("b1") == st


def test_recheck_still_runs_qaqc_if_purge_fails(monkeypatch, qaqc_calls):
    """A failed purge must not leave the batch stuck in PENDING with no QAQC run."""
    from app import store

    def boom(b):
        raise RuntimeError("db down")
    monkeypatch.setattr(store, "purge_staging", boom)
    put_batch("b1", "QAQC_FAIL")
    assert call("POST", "/ingest/b1/recheck", path_params={"batch_id": "b1"})[0] == 202
    assert len(qaqc_calls) == 1


def test_recheck_status_race(monkeypatch):
    from app import main as m
    put_batch("b1", "QAQC_PASS")
    real_get = m.get_batch

    def get_then_change(b):
        out = real_get(b)
        put_batch("b1", "PROMOTED")
        return out
    monkeypatch.setattr(m, "get_batch", get_then_change)
    assert call("POST", "/ingest/b1/recheck", path_params={"batch_id": "b1"})[0] == 409


def test_recheck_qaqc_invoke_failure(monkeypatch):
    from app import main as m

    def boom(b):
        raise RuntimeError("lambda down")
    monkeypatch.setattr(m, "invoke_qaqc", boom)
    put_batch("b1", "QAQC_FAIL")
    assert call("POST", "/ingest/b1/recheck", path_params={"batch_id": "b1"})[0] == 500


def test_recheck_unknown_batch():
    assert call("POST", "/ingest/zz/recheck", path_params={"batch_id": "zz"})[0] == 404


# --- delete ----------------------------------------------------------------------------------

def test_delete_removes_that_batch_everywhere_and_nothing_else():
    put_batch("batch-1", "QAQC_FAIL")
    put_batch("batch-10", "QAQC_FAIL")           # prefix of one id must not match the other
    for k in ("ingestion/batch-1/raw/traits.csv", "ingestion/batch-1/qaqc_report.json",
              "ingestion/batch-10/raw/traits.csv"):
        put_file(k)
    fresh_db.execute("INSERT INTO vswir_plants_staging.doi (campaign_name, doi, citation_text, role, batch_id) "
                     "VALUES ('SHIFT', '10.1000/b10', 'b10', 'campaign_overview', 'batch-10')")
    prod_before = fresh_db.rows("SELECT count(*) FROM vswir_plants.pixel")

    status, _ = call("DELETE", "/ingest/batch-1", path_params={"batch_id": "batch-1"})
    assert status == 200
    assert record("batch-1") is None and staged_rows("batch-1") == 0
    assert s3_keys() == ["ingestion/batch-10/raw/traits.csv", "ingestion/bundle_config.json"]
    assert record("batch-10") is not None and staged_rows("batch-10") == 1
    assert fresh_db.rows("SELECT count(*) FROM vswir_plants.pixel") == prod_before


def test_delete_handles_many_files(monkeypatch):
    """S3 lists 1,000 keys per page; every page must be deleted."""
    from app import store
    put_batch("b1", "QAQC_FAIL")
    for i in range(5):
        put_file(f"ingestion/b1/raw/f{i}.csv")
    real = store.s3.list_objects_v2
    monkeypatch.setattr(store.s3, "list_objects_v2", lambda **kw: real(**kw, MaxKeys=2))
    assert call("DELETE", "/ingest/b1", path_params={"batch_id": "b1"})[0] == 200
    assert s3_keys("ingestion/b1/") == []


@pytest.mark.parametrize("st", ["PENDING", "QAQC_RUNNING", "PROMOTED"])
def test_cannot_delete_while_checking_or_after_promotion(st):
    put_batch("batch-1", st)
    put_file("ingestion/batch-1/raw/traits.csv")
    assert call("DELETE", "/ingest/batch-1", path_params={"batch_id": "batch-1"})[0] == 409
    assert record("batch-1") is not None and s3_keys("ingestion/batch-1/") != [] and staged_rows("batch-1") > 0


def test_failed_delete_keeps_the_record_so_it_can_be_retried(monkeypatch):
    from app import store

    def boom(b):
        raise RuntimeError("db down")
    monkeypatch.setattr(store, "purge_staging", boom)
    put_batch("b1", "QAQC_FAIL")
    assert call("DELETE", "/ingest/b1", path_params={"batch_id": "b1"})[0] == 500
    assert record("b1") is not None


def test_delete_unknown_batch():
    assert call("DELETE", "/ingest/zz", path_params={"batch_id": "zz"})[0] == 404


def test_purge_rolls_back_if_a_table_fails(monkeypatch):
    from app import staging_db
    before = staged_rows("batch-1")
    monkeypatch.setattr(staging_db, "STAGING_TABLES", staging_db.STAGING_TABLES[:3] + ["no_such_table"])
    with pytest.raises(Exception):
        staging_db.purge_staging("batch-1")
    assert staged_rows("batch-1") == before


# --- errors reading DynamoDB / S3 ------------------------------------------------------------

@pytest.mark.parametrize("method,path,params", [
    ("GET", "/ingest/b1", {"batch_id": "b1"}),
    ("GET", "/x", {"batch_id": "b1", "slot": "doi"}),
    ("POST", "/ingest/b1/recheck", {"batch_id": "b1"}),
    ("DELETE", "/ingest/b1", {"batch_id": "b1"}),
])
def test_dynamodb_read_failure_is_500(monkeypatch, method, path, params):
    from app import main as m

    def boom(b):
        raise RuntimeError("ddb")
    monkeypatch.setattr(m, "get_batch", boom)
    assert call(method, path, path_params=params)[0] == 500


@pytest.mark.parametrize("name,method,path", [
    ("get_file_slots", "GET", "/ingest/config"),
    ("get_upload_urls", "POST", "/ingest/upload-urls"),
    ("list_batches", "GET", "/ingest"),
])
def test_other_failures_are_500(monkeypatch, name, method, path):
    from app import main as m

    def boom(*a):
        raise RuntimeError("down")
    monkeypatch.setattr(m, name, boom)
    assert call(method, path)[0] == 500


# --- auth and routing ---------------------------------------------------------------------------

@pytest.mark.parametrize("groups", ["[superadmins]", "[admins superadmins]"])
def test_superadmins_allowed(groups):
    assert call("GET", "/ingest/config", claims={"cognito:groups": groups})[0] == 200


@pytest.mark.parametrize("claims", [{"cognito:groups": "[admins]"}, {"cognito:groups": ""}, None])
def test_others_refused(claims):
    assert call("GET", "/ingest/config", claims=claims)[0] == 403


def test_malformed_auth():
    event = {"rawPath": "/ingest", "requestContext": {"http": {"method": "GET"}, "authorizer": "garbage"}}
    assert main.lambda_handler(event, None)["statusCode"] == 401


def test_unknown_route():
    assert call("PUT", "/ingest")[0] == 404


def test_username_defaults():
    from app.auth import get_username
    assert get_username({}) == "unknown"


def test_get_batch_without_report():
    put_batch("b1", "PENDING")
    status, body = call("GET", "/ingest/b1", path_params={"batch_id": "b1"})
    assert status == 200 and body["status"] == "PENDING" and "qaqc_report_presigned_url" not in body


def test_list_values_are_not_returned():
    """_deserialize skips DynamoDB list ("L") values; QAQC writes only S, N and M today."""
    put_batch("b1", "QAQC_FAIL", tags={"L": [{"S": "a"}]})
    assert "tags" not in call("GET", "/ingest/b1", path_params={"batch_id": "b1"})[1]


def test_delete_batch_with_no_files():
    put_batch("b1", "REJECTED")
    assert call("DELETE", "/ingest/b1", path_params={"batch_id": "b1"})[0] == 200
    assert record("b1") is None
