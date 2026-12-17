"""
Fake AWS for the Lambda tests (moto), started before any Lambda code is
imported, since the Lambdas create boto3 clients and read their DB secret at
import time. Also: a loader for a Lambda's `app` package. Every Lambda names
its package `app`, so loading a second one sets the first aside and restores it.
"""
import importlib
import json
import os
import sys

from moto import mock_aws

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
REGION = "us-west-2"

os.environ.update({
    "AWS_REGION": REGION,
    "AWS_DEFAULT_REGION": REGION,
    "AWS_ACCESS_KEY_ID": "test",
    "AWS_SECRET_ACCESS_KEY": "test",
    "DB_SECRET_ARN": "test-db-secret",
})

_aws = mock_aws()
_aws.start()

import boto3  # noqa: E402

# The DB secret the Lambdas read: the test Postgres, as `authenticator` (the
# role the API and worker use in production), so missing GRANTs fail here.
boto3.client("secretsmanager", region_name=REGION).create_secret(
    Name="test-db-secret",
    SecretString=json.dumps({
        "host": os.environ.get("TEST_DB_HOST", "localhost"),
        "username": "authenticator",
        "password": "test",
    }),
)


def db_secret(name, username):
    """Another DB secret (the ingestion Lambdas each have their own login)."""
    boto3.client("secretsmanager", region_name=REGION).create_secret(
        Name=name,
        SecretString=json.dumps({
            "host": os.environ.get("TEST_DB_HOST", "localhost"), "port": 5432,
            "dbname": "vswirplants", "username": username, "password": "test",
        }),
    )
    return name


def dynamo_table(name, key="job_id"):
    boto3.client("dynamodb", region_name=REGION).create_table(
        TableName=name, BillingMode="PAY_PER_REQUEST",
        KeySchema=[{"AttributeName": key, "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"}])
    return name


def lambda_dir(name):
    return os.path.join(REPO, "api", "backend", *name.split("/"))


def _app_modules():
    return {k: m for k, m in sys.modules.items() if k == "app" or k.startswith("app.")}


def use_lambda(name):
    """Make `import app...` mean this Lambda's package for the rest of the run."""
    sys.path.insert(0, lambda_dir(name))
    return importlib.import_module("app.main")


def load_lambda_aside(name):
    """Import another Lambda's app.main without disturbing the current `app`."""
    saved = _app_modules()
    for k in saved:
        del sys.modules[k]
    sys.path.insert(0, lambda_dir(name))
    try:
        return importlib.import_module("app.main")
    finally:
        sys.path.pop(0)
        for k in _app_modules():
            del sys.modules[k]
        sys.modules.update(saved)
