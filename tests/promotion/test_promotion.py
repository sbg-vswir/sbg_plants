"""
Promotion: a QAQC-passed batch moves from vswir_plants_staging to vswir_plants.

What must hold for the science:
  - every staged row arrives in production exactly once, every column unchanged
  - nothing already in production changes
  - on any failure nothing is promoted and the staged batch is left intact
  - only that batch moves; other staged batches stay

Runs as the `ingestion_promotion` login with schema/grant.sql's grants.
Fixture batch 'batch-1': granule G3, plot E (plot_id 5), pixels 501/502 with
spectra, trait E nitrogen 3.0, DOI 10.1000/staged-overview.
"""
import json
from collections import Counter

import boto3
import pytest

from conftest import main
import fresh_db

SUPERADMIN = {"requestContext": {"authorizer": {"jwt": {"claims": {"cognito:groups": "[superadmins]"}}}}}
ADMIN = {"requestContext": {"authorizer": {"jwt": {"claims": {"cognito:groups": "[admins]"}}}}}


def set_status(batch_id, status):
    boto3.client("dynamodb", region_name="us-west-2").put_item(
        TableName="ingestion-jobs", Item={"job_id": {"S": batch_id}, "status": {"S": status}})


def status_of(batch_id):
    item = boto3.client("dynamodb", region_name="us-west-2").get_item(
        TableName="ingestion-jobs", Key={"job_id": {"S": batch_id}}).get("Item", {})
    return item.get("status", {}).get("S"), item.get("promoted_at", {}).get("S")


def promote(batch_id="batch-1", claims=SUPERADMIN):
    resp = main.lambda_handler({**claims, "pathParameters": {"batch_id": batch_id}}, None)
    return resp["statusCode"], json.loads(resp["body"])


def table_rows(schema, table, cols, where=""):
    return Counter(repr(r) for r in fresh_db.rows(f"SELECT {cols} FROM {schema}.{table} {where}"))


def snapshot_production():
    from app.promote import PROMOTIONS
    return {t: table_rows("vswir_plants", t, prod) for t, prod, _ in PROMOTIONS}


def staged(batch_id):
    from app.promote import PROMOTIONS
    return {t: table_rows("vswir_plants_staging", t, sel, f"WHERE batch_id = '{batch_id}'")
            for t, _, sel in PROMOTIONS}


# ---------------------------------------------------------------------------

def test_every_staged_row_arrives_exactly_once_and_unchanged():
    set_status("batch-1", "QAQC_PASS")
    before, expected = snapshot_production(), staged("batch-1")
    assert sum(sum(c.values()) for c in expected.values()) > 0

    status, body = promote()
    assert status == 200, body

    after = snapshot_production()
    for table in after:
        added = after[table] - before[table]
        assert added == expected[table], f"{table}: production gained {added}, staged {expected[table]}"
        assert before[table] - after[table] == Counter(), f"{table}: existing production rows changed"


def test_promoted_data_is_what_was_staged():
    set_status("batch-1", "QAQC_PASS")
    assert promote()[0] == 200
    assert fresh_db.rows("SELECT plot_id, plot_name, site_id FROM vswir_plants.plot WHERE plot_id = 5") == [(5, "E", "S3")]
    assert fresh_db.rows("SELECT pixel_id, plot_id, granule_id FROM vswir_plants.pixel WHERE granule_id = 'G3' ORDER BY 1") \
        == [(501, 5, "G3"), (502, 5, "G3")]
    assert fresh_db.rows("SELECT pixel_id, radiance FROM vswir_plants.extracted_spectra WHERE pixel_id > 500 ORDER BY 1") \
        == [(501, [501.5, 502.5, 503.5]), (502, [502.5, 503.5, 504.5])]
    assert fresh_db.rows("SELECT plot_id, trait::text, value FROM vswir_plants.leaf_traits WHERE plot_id = 5") \
        == [(5, "nitrogen", 3.0)]
    # the production views (what the API serves) show the promoted plot with its pixels
    assert fresh_db.rows("SELECT plot_id, granule_ids FROM vswir_plants.plot_shape_view WHERE plot_id = 5") == [(5, ["G3"])]


def test_staging_is_emptied_for_that_batch_and_job_marked_promoted():
    set_status("batch-1", "QAQC_PASS")
    status, body = promote()
    assert body["status"] == "PROMOTED" and body["batch_id"] == "batch-1"
    for table, c in staged("batch-1").items():
        assert not c, f"staging.{table} still has batch-1 rows"
    st, at = status_of("batch-1")
    assert st == "PROMOTED" and at == body["promoted_at"]


def test_other_staged_batches_stay():
    fresh_db.execute("INSERT INTO vswir_plants_staging.doi (campaign_name, doi, citation_text, role, batch_id) "
                     "VALUES ('SHIFT', '10.1000/other', 'other batch', 'campaign_overview', 'batch-2')")
    set_status("batch-1", "QAQC_PASS")
    assert promote()[0] == 200
    assert fresh_db.rows("SELECT doi FROM vswir_plants_staging.doi WHERE batch_id = 'batch-2'") == [("10.1000/other",)]
    assert fresh_db.rows("SELECT count(*) FROM vswir_plants.doi WHERE doi = '10.1000/other'") == [(0,)]


def test_conflict_promotes_nothing_and_keeps_the_batch():
    """Another batch put granule G3 into production after this one passed QAQC.
    Tables promoted before granule (campaign, sensor_campaign, doi) must roll back too."""
    fresh_db.execute("""
        INSERT INTO vswir_plants.granule (granule_id, campaign_name, sensor_name, sensor_date, acquisition_start_time,
                                          acquisition_date, cloudy_conditions, cloud_type, gsd, raster_epsg)
        VALUES ('G3', 'SHIFT', 'AVIRIS-NG', '2022-01-01', '10:00', '2022-05-01', 'not recorded', 'haze', 1, 32611)
    """)
    set_status("batch-1", "QAQC_PASS")
    before, staged_before = snapshot_production(), staged("batch-1")
    assert staged_before["doi"], "fixture should stage a DOI, promoted before the granule"

    status, body = promote()
    assert status == 500 and "recheck the batch" in body["message"] and "granule" in body["message"]
    assert snapshot_production() == before          # the DOI promoted first was rolled back
    assert staged("batch-1") == staged_before       # batch intact, can be rechecked
    assert status_of("batch-1")[0] == "QAQC_PASS"


def test_promoting_twice_is_refused():
    set_status("batch-1", "QAQC_PASS")
    assert promote()[0] == 200
    status, body = promote()
    assert status == 409 and "PROMOTED" in body["message"]


@pytest.mark.parametrize("st", ["QAQC_FAIL", "QAQC_RUNNING", "UPLOADED", "REJECTED"])
def test_only_passed_batches_promote(st):
    set_status("batch-1", st)
    before = snapshot_production()
    status, body = promote()
    assert status == 409 and st in body["message"]
    assert snapshot_production() == before


def test_unknown_batch():
    assert promote("nope")[0] == 404


def test_missing_batch_id():
    resp = main.lambda_handler({**SUPERADMIN, "pathParameters": None}, None)
    assert resp["statusCode"] == 400


def test_admins_who_are_not_superadmins_are_refused():
    set_status("batch-1", "QAQC_PASS")
    assert promote(claims=ADMIN)[0] == 403
    assert status_of("batch-1")[0] == "QAQC_PASS"


def test_no_login_is_refused():
    assert promote(claims={})[0] == 403


def test_malformed_auth_is_unauthorized():
    assert main.lambda_handler({"requestContext": "garbage"}, None)["statusCode"] == 401


def test_username_helper():
    from app.auth import get_username
    assert get_username({"cognito:username": "u1"}) == "u1"
    assert get_username({}) == "unknown"


def test_connection_is_reused():
    from app import db
    assert db.get_connection() is db.get_connection()
