import json
import os
import sys

import boto3
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import REGION, REPO, db_secret, dynamo_table, use_lambda  # noqa: E402
import fresh_db  # noqa: E402

BUCKET, TABLE = "test-config", "ingestion-jobs"
os.environ.update({"CONFIG_BUCKET": BUCKET, "STAGING_DB_SECRET_ARN": db_secret("staging-secret", "ingestion_staging"),
                   "JOB_TABLE": dynamo_table(TABLE)})
s3 = boto3.client("s3", region_name=REGION)
s3.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION})
with open(os.path.join(REPO, "api", "backend", "ingestion", "bundle_config.json"), "rb") as f:
    s3.put_object(Bucket=BUCKET, Key="ingestion/bundle_config.json", Body=f.read())

main = use_lambda("ingestion/qaqc")

SLOT_EXT = json.load(open(os.path.join(REPO, "api", "backend", "ingestion", "bundle_config.json")))["file_slots"]


def upload(batch_id, files):
    for slot, body in files.items():
        s3.put_object(Bucket=BUCKET, Key=f"ingestion/{batch_id}/raw/{slot}{SLOT_EXT[slot]}", Body=body)


def run_qaqc(batch_id, files):
    """Upload the files, run QAQC; return (status, full report from S3)."""
    upload(batch_id, files)
    boto3.client("dynamodb", region_name=REGION).put_item(
        TableName=TABLE, Item={"job_id": {"S": batch_id}, "status": {"S": "PENDING"}})
    main.lambda_handler({"batch_id": batch_id}, None)
    item = boto3.client("dynamodb", region_name=REGION).get_item(
        TableName=TABLE, Key={"job_id": {"S": batch_id}})["Item"]
    report = json.loads(s3.get_object(Bucket=BUCKET, Key=f"ingestion/{batch_id}/qaqc_report.json")["Body"].read())
    return item["status"]["S"], report, item


def messages(report, kind="errors"):
    return [m["message"] for f in report["files"].values() if isinstance(f, dict) for m in f.get(kind, [])]


@pytest.fixture(autouse=True)
def fresh_database():
    from app import db
    if db._engine is not None:
        db._engine.dispose()
    fresh_db.reset()
    for o in s3.list_objects_v2(Bucket=BUCKET, Prefix="ingestion/").get("Contents", []):
        if o["Key"] != "ingestion/bundle_config.json":
            s3.delete_object(Bucket=BUCKET, Key=o["Key"])
    yield
