"""
Shared setup for tests that run the spectra worker Lambda: fake S3 bucket and
DynamoDB job table, as the worker's env vars name them.
"""
import csv
import io
import json
import os

import boto3

from aws_fakes import REGION

BUCKET = "test-exports"
JOB_TABLE = "export-jobs"
os.environ.update({"S3_BUCKET": BUCKET, "JOB_TABLE": JOB_TABLE})

boto3.client("s3", region_name=REGION).create_bucket(
    Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": REGION})
boto3.client("dynamodb", region_name=REGION).create_table(
    TableName=JOB_TABLE, BillingMode="PAY_PER_REQUEST",
    KeySchema=[{"AttributeName": "job_id", "KeyType": "HASH"}],
    AttributeDefinitions=[{"AttributeName": "job_id", "AttributeType": "S"}])


def sqs_event(*bodies):
    """An SQS-triggered Lambda event carrying these message bodies."""
    return {"Records": [{"body": b if isinstance(b, str) else json.dumps(b)} for b in bodies]}


def job(job_id):
    item = boto3.client("dynamodb", region_name=REGION).get_item(
        TableName=JOB_TABLE, Key={"job_id": {"S": job_id}}).get("Item", {})
    return {k: list(v.values())[0] for k, v in item.items()}


def s3_keys():
    r = boto3.client("s3", region_name=REGION).list_objects_v2(Bucket=BUCKET)
    return sorted(o["Key"] for o in r.get("Contents", []))


def read_csv(key):
    body = boto3.client("s3", region_name=REGION).get_object(Bucket=BUCKET, Key=key)["Body"].read().decode()
    return list(csv.reader(io.StringIO(body)))


def open_uploads():
    return boto3.client("s3", region_name=REGION).list_multipart_uploads(Bucket=BUCKET).get("Uploads", [])


def clear_bucket():
    s3 = boto3.client("s3", region_name=REGION)
    for k in s3_keys():
        s3.delete_object(Bucket=BUCKET, Key=k)
