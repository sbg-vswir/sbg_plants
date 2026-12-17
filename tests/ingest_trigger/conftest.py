import json
import os
import sys

import boto3
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import REGION, REPO, db_secret, use_lambda  # noqa: E402
import fresh_db  # noqa: E402

BUCKET, TABLE = "test-config", "ingestion-jobs"
os.environ.update({
    "CONFIG_BUCKET": BUCKET, "JOB_TABLE": TABLE, "QAQC_FUNCTION_NAME": "test-qaqc",
    "STAGING_DB_SECRET_ARN": db_secret("staging-secret", "ingestion_staging"),
})

s3 = boto3.client("s3", region_name=REGION)
s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION})
# the real bundle config from the repo, as uploaded to the config bucket
with open(os.path.join(REPO, "api", "backend", "ingestion", "bundle_config.json"), "rb") as f:
    s3.put_object(Bucket=BUCKET, Key="ingestion/bundle_config.json", Body=f.read())

# the job table as terraform defines it, with the job_type-index (job_type, created_at)
boto3.client("dynamodb", region_name=REGION).create_table(
    TableName=TABLE, BillingMode="PAY_PER_REQUEST",
    KeySchema=[{"AttributeName": "job_id", "KeyType": "HASH"}],
    AttributeDefinitions=[{"AttributeName": a, "AttributeType": "S"} for a in ("job_id", "job_type", "created_at")],
    GlobalSecondaryIndexes=[{
        "IndexName": "job_type-index",
        "KeySchema": [{"AttributeName": "job_type", "KeyType": "HASH"},
                      {"AttributeName": "created_at", "KeyType": "RANGE"}],
        "Projection": {"ProjectionType": "ALL"},
    }])

main = use_lambda("ingestion/ingest_trigger")


class FakeLambda:
    """Records QAQC invocations instead of running the QAQC Lambda."""
    def __init__(self):
        self.calls = []

    def invoke(self, **kw):
        self.calls.append({**kw, "Payload": json.loads(kw["Payload"])})


@pytest.fixture(autouse=True)
def qaqc_calls(monkeypatch):
    from app import store
    fake = FakeLambda()
    monkeypatch.setattr(store, "lambda_", fake)
    fresh_db.reset()
    # empty the job table and the batch files between tests
    ddb = boto3.client("dynamodb", region_name=REGION)
    for item in ddb.scan(TableName=TABLE)["Items"]:
        ddb.delete_item(TableName=TABLE, Key={"job_id": item["job_id"]})
    for o in s3.list_objects_v2(Bucket=BUCKET, Prefix="ingestion/").get("Contents", []):
        if o["Key"] != "ingestion/bundle_config.json":
            s3.delete_object(Bucket=BUCKET, Key=o["Key"])
    yield fake.calls
