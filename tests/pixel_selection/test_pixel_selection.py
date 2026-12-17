"""
POST /run_algorithm: pixel id ranges in -> one AWS Batch ISOFIT job per
(campaign, sensor, sensor_date, granule) chunk of at most BATCH_SIZE pixels (2 here).

What must hold: every requested pixel that exists is processed exactly once,
in a job for its own granule and calibration, against the schema asked for;
pixels outside the ranges, or not in that schema, are not; and DynamoDB has the
records job_status and promotion rely on.
Fixture pixels — production: G1 101 102 201 301 302 303, G2 111 401; staging: G3 501 502.
"""
import json

import pytest

from conftest import TABLE, ddb, main

SUPER = {"cognito:groups": "[superadmins]", "cognito:username": "sam"}


def call(body, claims=SUPER):
    event = {"body": json.dumps(body)}
    if claims is not None:
        event["requestContext"] = {"authorizer": {"jwt": {"claims": claims}}}
    resp = main.lambda_handler(event, None)
    return resp["statusCode"], json.loads(resp["body"])


def env(job):
    return {e["name"]: e["value"] for e in job["containerOverrides"]["environment"]}


def items():
    return {i["job_id"]["S"]: {k: list(v.values())[0] for k, v in i.items()}
            for i in ddb.scan(TableName=TABLE)["Items"]}


def run(ranges, **body):
    return call({"pixel_ranges": {"SHIFT|AVIRIS-NG|2022-01-01": ranges}, **body})


# --- the jobs submitted ---------------------------------------------------------------------------

def test_every_pixel_once_grouped_by_granule(batch):
    status, body = run([[100, 450]])
    assert status == 202
    jobs = [env(j) for j in batch["submitted"]]
    by_granule = {}
    for j in jobs:
        ids = [int(i) for i in j["PIXEL_IDS"].split(",")]
        assert 1 <= len(ids) <= 2                                      # BATCH_SIZE
        rec = items()[j["JOB_ID"]]
        by_granule.setdefault(rec["granule_id"], []).extend(ids)
        assert json.loads(rec["pixel_ids"]) == ids and int(rec["pixel_count"]) == len(ids)
        assert (j["CAMPAIGN_NAME"], j["SENSOR_NAME"], j["SENSOR_DATE"], j["DB_SCHEMA"]) == \
               ("SHIFT", "AVIRIS-NG", "2022-01-01", "vswir_plants")
    assert {g: sorted(v) for g, v in by_granule.items()} == {"G1": [101, 102, 201, 301, 302, 303], "G2": [111, 401]}
    assert body["job_count"] == len(jobs) == 4 and body["granule_count"] == 2


def test_only_pixels_in_the_ranges(batch):
    run([[102, 102], [300, 302]])
    got = sorted(int(i) for j in batch["submitted"] for i in env(j)["PIXEL_IDS"].split(","))
    assert got == [102, 301, 302]


def test_staging_schema(batch):
    status, body = run([[500, 600]], schema="staging")
    assert status == 202
    [job] = batch["submitted"]
    assert env(job)["PIXEL_IDS"] == "501,502" and env(job)["DB_SCHEMA"] == "vswir_plants_staging"
    assert items()[env(job)["JOB_ID"]]["schema"] == "staging"


def test_staged_pixels_are_not_in_production(batch):
    assert run([[500, 600]])[0] == 400 and batch["submitted"] == []


def test_records_link_children_to_parent(batch):
    _, body = run([[101, 102]])
    recs = items()
    parent = recs[body["parent_job_id"]]
    assert parent["job_type"] == "isofit_parent" and parent["status"] == "submitted"
    assert parent["submitted_by"] == "sam" and parent["algorithm"] == "isofit"
    [child] = [r for r in recs.values() if r.get("parent_job_id") == body["parent_job_id"]]
    assert child["job_type"] == "inversion" and child["batch_job_id"] == "batch-1"
    assert batch["submitted"][0]["jobQueue"] == "isofit-queue"
    assert batch["submitted"][0]["jobDefinition"] == "isofit-def"


def test_batch_failure_marks_the_child_failed(batch):
    batch["fail"] = True
    with pytest.raises(RuntimeError):
        run([[101, 101]])
    [child] = [r for r in items().values() if "parent_job_id" in r]
    assert child["status"] == "failed"


# --- refused requests -----------------------------------------------------------------------------

@pytest.mark.parametrize("claims", [None, {"cognito:groups": "[admins]"}, {"cognito:groups": "[users]"}])
def test_superadmins_only(batch, claims):
    assert call({"pixel_ranges": {"a|b": [[1, 2]]}}, claims)[0] == 403
    assert batch["submitted"] == [] and items() == {}


@pytest.mark.parametrize("body,msg", [
    ({"algorithm": "magic", "pixel_ranges": {"a|b": [[1, 2]]}}, "unknown algorithm"),
    ({"schema": "public", "pixel_ranges": {"a|b": [[1, 2]]}}, "invalid schema"),
    ({}, "missing or invalid pixel_ranges"),
    ({"pixel_ranges": [[1, 2]]}, "missing or invalid pixel_ranges"),
    ({"pixel_ranges": {"nobar": [[1, 2]]}}, "invalid key"),
    ({"pixel_ranges": {"a|b": "1-2"}}, "must be a list"),
    ({"pixel_ranges": {"a|b": [[1, 2, 3]]}}, "integer pair"),
    ({"pixel_ranges": {"a|b": [["1; DROP TABLE pixel", 2]]}}, "integer pair"),
    ({"pixel_ranges": {"a|b": [[5000, 6000]]}}, "no pixels found"),
])
def test_bad_requests(batch, body, msg):
    status, resp = call(body)
    assert status == 400 and msg in resp["error"]
    assert batch["submitted"] == [] and items() == {}


def test_database_error(batch, monkeypatch):
    monkeypatch.setitem(main.DB_SCHEMAS, "production", "no_such_schema")
    status, resp = run([[101, 102]])
    assert status == 500 and resp["error"] == "database error"


@pytest.mark.parametrize("raw,msg", [("{not json", "not valid JSON"), ("[1, 2]", "must be a JSON object")])
def test_unreadable_body_is_400(batch, raw, msg):
    resp = main.lambda_handler({"body": raw, "requestContext": {"authorizer": {"jwt": {"claims": SUPER}}}}, None)
    assert resp["statusCode"] == 400 and msg in json.loads(resp["body"])["message"]
    assert batch["submitted"] == []


def test_empty_range_lists_find_nothing(batch):
    status, resp = call({"pixel_ranges": {"SHIFT|AVIRIS-NG|2022-01-01": []}})
    assert status == 400 and "no pixels found" in resp["error"]


def test_malformed_authorizer_is_500_not_a_crash(batch):
    assert main.lambda_handler({"requestContext": {"authorizer": "garbage"}}, None)["statusCode"] == 500
