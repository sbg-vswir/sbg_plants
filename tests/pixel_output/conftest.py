import os
import sys

import boto3
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import REGION, db_secret, use_lambda  # noqa: E402
import fresh_db  # noqa: E402

TABLE = "export-jobs"
os.environ.update(DYNAMODB_TABLE=TABLE, ISOFIT_DB_SECRET_ARN=db_secret("isofit-db-secret", "isofit"))
ddb = boto3.client("dynamodb", region_name=REGION)
ddb.create_table(
    TableName=TABLE, BillingMode="PAY_PER_REQUEST",
    KeySchema=[{"AttributeName": "job_id", "KeyType": "HASH"}],
    AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"} for n in ("job_id", "parent_job_id")],
    GlobalSecondaryIndexes=[{"IndexName": "parent_job_id-index", "Projection": {"ProjectionType": "ALL"},
                             "KeySchema": [{"AttributeName": "parent_job_id", "KeyType": "HASH"}]}],
)

main = use_lambda("pixel_output/promotion")


@pytest.fixture(autouse=True)
def fresh():
    from app import db
    if db._conn is not None:
        db._conn.close()
    db._conn = None
    fresh_db.reset()
    for item in ddb.scan(TableName=TABLE)["Items"]:
        ddb.delete_item(TableName=TABLE, Key={"job_id": item["job_id"]})
    yield
