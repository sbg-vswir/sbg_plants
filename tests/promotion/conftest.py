import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import db_secret, dynamo_table, use_lambda  # noqa: E402
import fresh_db  # noqa: E402

os.environ["PROMOTION_DB_SECRET_ARN"] = db_secret("promotion-secret", "ingestion_promotion")
os.environ["JOB_TABLE"] = dynamo_table("ingestion-jobs")

main = use_lambda("ingestion/promotion")


@pytest.fixture(autouse=True)
def fresh_database():
    from app import db
    if db._conn is not None:
        db._conn.close()
    db._conn = None
    fresh_db.reset()
    yield
