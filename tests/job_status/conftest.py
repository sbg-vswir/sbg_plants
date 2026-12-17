import os
import sys

import boto3
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import REGION, use_lambda  # noqa: E402

TABLE = "export-jobs"
os.environ["JOB_TABLE"] = TABLE
ddb = boto3.client("dynamodb", region_name=REGION)
# same keys and indexes as aws_dynamodb_table.export_jobs (terraform_deployment/modules/api/main.tf)
ddb.create_table(
    TableName=TABLE, BillingMode="PAY_PER_REQUEST",
    KeySchema=[{"AttributeName": "job_id", "KeyType": "HASH"}],
    AttributeDefinitions=[{"AttributeName": n, "AttributeType": "S"}
                          for n in ("job_id", "parent_job_id", "job_type", "created_at")],
    GlobalSecondaryIndexes=[
        {"IndexName": "parent_job_id-index", "Projection": {"ProjectionType": "ALL"},
         "KeySchema": [{"AttributeName": "parent_job_id", "KeyType": "HASH"}]},
        {"IndexName": "job_type-index", "Projection": {"ProjectionType": "ALL"},
         "KeySchema": [{"AttributeName": "job_type", "KeyType": "HASH"},
                       {"AttributeName": "created_at", "KeyType": "RANGE"}]},
    ],
)

main = use_lambda("job_status")


@pytest.fixture(autouse=True)
def empty_table():
    for item in ddb.scan(TableName=TABLE)["Items"]:
        ddb.delete_item(TableName=TABLE, Key={"job_id": item["job_id"]})
    yield
