"""
Shared setup for the database API test suites (imported by their conftest.py).

The Lambda code runs unchanged, with AWS faked (aws_fakes.py). SQS holds the
queue the async views send jobs to.
"""
import json
import os

import boto3
import pytest

from aws_fakes import REGION, use_lambda

_queue_url = boto3.client("sqs", region_name="us-west-2").create_queue(QueueName="spectra-jobs")["QueueUrl"]
os.environ["SQS_QUEUE_URL"] = _queue_url

main = use_lambda("database_api")  # imports db.py, which reads the secret


ADMIN = {"requestContext": {"authorizer": {"claims": {"cognito:groups": "[admins]"}}}}
USER = {"requestContext": {"authorizer": {"claims": {"cognito:groups": "[users]"}}}}


def call(path, body=None, method="POST", claims=None, query=None):
    """Invoke the Lambda handler like API Gateway does; return (status, parsed body)."""
    event = {"rawPath": path, "httpMethod": method}
    if body is not None:
        event["body"] = body if isinstance(body, str) else json.dumps(body)
    if query is not None:
        event["queryStringParameters"] = query
    if claims:
        event.update(claims)
    resp = main.lambda_handler(event, None)
    raw = resp.get("body")
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except json.JSONDecodeError:
        parsed = raw
    return resp["statusCode"], parsed, resp


@pytest.fixture
def sqs_messages():
    """Drain and return the bodies of messages the API sent to the jobs queue."""
    def _read():
        sqs = boto3.client("sqs", region_name="us-west-2")
        out = []
        while True:
            r = sqs.receive_message(QueueUrl=_queue_url, MaxNumberOfMessages=10)
            msgs = r.get("Messages", [])
            if not msgs:
                return out
            for m in msgs:
                out.append(json.loads(m["Body"]))
                sqs.delete_message(QueueUrl=_queue_url, ReceiptHandle=m["ReceiptHandle"])
    _read()  # start empty
    return _read
