import os
import sys

import boto3
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import REGION, dynamo_table, use_lambda  # noqa: E402

TABLE = "export-jobs"
os.environ.update(DYNAMODB_TABLE=TABLE, DB_SECRET_ARN="test-db-secret", BATCH_SIZE="2",
                  BATCH_JOB_QUEUE="isofit-queue", BATCH_JOB_DEFINITION="isofit-def")
ddb = boto3.client("dynamodb", region_name=REGION)
dynamo_table(TABLE, "job_id")

main = use_lambda("pixel_selection")


@pytest.fixture(autouse=True)
def empty_table():
    for item in ddb.scan(TableName=TABLE)["Items"]:
        ddb.delete_item(TableName=TABLE, Key={"job_id": item["job_id"]})
    yield


@pytest.fixture
def batch(monkeypatch):
    """Fake AWS Batch submit_job; records each submission. Set fail=True to make it raise."""
    state = {"submitted": [], "fail": False}

    def submit_job(**kw):
        if state["fail"]:
            raise RuntimeError("queue disabled")
        state["submitted"].append(kw)
        return {"jobId": f"batch-{len(state['submitted'])}"}
    monkeypatch.setattr(main.batch, "submit_job", submit_job)
    return state
