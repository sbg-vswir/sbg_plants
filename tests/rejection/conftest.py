import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import db_secret, dynamo_table, use_lambda  # noqa: E402
import fresh_db  # noqa: E402

os.environ["STAGING_DB_SECRET_ARN"] = db_secret("staging-secret", "ingestion_staging")
os.environ["JOB_TABLE"] = dynamo_table("ingestion-jobs")

main = use_lambda("ingestion/rejection")


@pytest.fixture(autouse=True)
def fresh_database():
    fresh_db.reset()
    yield
