"""
Rejection: a superadmin discards a staged batch. Its staging rows are deleted,
nothing in production or in other batches is touched, and the job is REJECTED.
Runs as the `ingestion_staging` login. Fixture batch 'batch-1' is described in
tests/db/fixtures.sql.
"""
import json
from collections import Counter

import boto3
import pytest

from conftest import main
import fresh_db

STAGING_TABLES = ["extracted_spectra", "pixel", "leaf_traits", "sample", "insitu_plot_event",
                  "plot_raster_intersect", "plot", "plot_shape", "granule", "sensor_campaign", "doi", "campaign"]


def claims(groups):
    """Groups as API Gateway passes Cognito's claim: a bracketed, space-separated string."""
    return {"requestContext": {"authorizer": {"jwt": {"claims": {"cognito:groups": groups}}}}}


SUPERADMIN = claims("[superadmins]")


def set_status(batch_id, status):
    boto3.client("dynamodb", region_name="us-west-2").put_item(
        TableName="ingestion-jobs", Item={"job_id": {"S": batch_id}, "status": {"S": status}})


def status_of(batch_id):
    item = boto3.client("dynamodb", region_name="us-west-2").get_item(
        TableName="ingestion-jobs", Key={"job_id": {"S": batch_id}}).get("Item", {})
    return item.get("status", {}).get("S")


def reject(batch_id="batch-1", who=SUPERADMIN):
    resp = main.lambda_handler({**who, "pathParameters": {"batch_id": batch_id}}, None)
    return resp["statusCode"], json.loads(resp["body"])


def staged_counts(batch_id):
    return {t: fresh_db.rows(f"SELECT count(*) FROM vswir_plants_staging.{t} WHERE batch_id = %s", (batch_id,))[0][0]
            for t in STAGING_TABLES}


def production():
    return {t: Counter(repr(r) for r in fresh_db.rows(f"SELECT * FROM vswir_plants.{t}"))
            for t in STAGING_TABLES}


def test_rejecting_deletes_only_that_batch():
    fresh_db.execute("INSERT INTO vswir_plants_staging.doi (campaign_name, doi, citation_text, role, batch_id) "
                     "VALUES ('SHIFT', '10.1000/other', 'other batch', 'campaign_overview', 'batch-2')")
    set_status("batch-1", "QAQC_PASS")
    prod_before = production()
    assert sum(staged_counts("batch-1").values()) > 0

    status, body = reject()
    assert status == 200, body
    assert body == {"batch_id": "batch-1", "status": "REJECTED"}
    assert set(staged_counts("batch-1").values()) == {0}
    assert staged_counts("batch-2")["doi"] == 1
    assert production() == prod_before
    assert status_of("batch-1") == "REJECTED"


@pytest.mark.parametrize("groups", ["[superadmins]", "[admins superadmins]", "[superadmins admins]"])
def test_superadmins_can_reject(groups):
    """Cognito group claims arrive as '[g1 g2]' (see promotion's auth.py)."""
    set_status("batch-1", "QAQC_FAIL")
    assert reject(who=claims(groups))[0] == 200


@pytest.mark.parametrize("groups", ["[admins]", "[]", "", "[superadminsX]"])
def test_others_cannot(groups):
    set_status("batch-1", "QAQC_PASS")
    assert reject(who=claims(groups))[0] == 403
    assert sum(staged_counts("batch-1").values()) > 0


def test_no_login():
    assert main.lambda_handler({"pathParameters": {"batch_id": "batch-1"}}, None)["statusCode"] == 403


def test_malformed_auth():
    assert main.lambda_handler({"requestContext": "garbage"}, None)["statusCode"] == 401


def test_promoted_batch_cannot_be_rejected():
    set_status("batch-1", "PROMOTED")
    status, body = reject()
    assert status == 409
    assert sum(staged_counts("batch-1").values()) > 0


def test_unknown_batch():
    assert reject("nope")[0] == 404


def test_missing_batch_id():
    assert main.lambda_handler({**SUPERADMIN, "pathParameters": None}, None)["statusCode"] == 400


def test_database_failure_leaves_batch_and_status(monkeypatch):
    set_status("batch-1", "QAQC_PASS")

    def boom():
        raise RuntimeError("db down")
    monkeypatch.setattr(main, "_get_connection", boom)
    status, body = reject()
    assert status == 500 and "db down" in body["message"]
    assert status_of("batch-1") == "QAQC_PASS"


def test_partial_failure_rolls_back(monkeypatch):
    """If one delete fails, none of the batch's rows are deleted."""
    set_status("batch-1", "QAQC_PASS")
    before = staged_counts("batch-1")
    monkeypatch.setattr(main, "STAGING_TABLES", main.STAGING_TABLES[:3] + ["no_such_table"])
    assert reject()[0] == 500
    assert staged_counts("batch-1") == before
