import os
import sys

import boto3
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "support"))
from aws_fakes import REGION, use_lambda  # noqa: E402

idp = boto3.client("cognito-idp", region_name=REGION)
POOL = idp.create_user_pool(PoolName="test")["UserPool"]["Id"]
os.environ["COGNITO_USER_POOL_ID"] = POOL
for g in ("users", "admins", "superadmins"):
    idp.create_group(UserPoolId=POOL, GroupName=g)

main = use_lambda("admin_tool")


@pytest.fixture(autouse=True)
def users():
    """Fresh users each test: alice (user), adam (admin), sam (superadmin)."""
    for u in idp.list_users(UserPoolId=POOL)["Users"]:
        idp.admin_delete_user(UserPoolId=POOL, Username=u["Username"])
    for name, group in (("alice", "users"), ("adam", "admins"), ("sam", "superadmins")):
        idp.admin_create_user(UserPoolId=POOL, Username=name, TemporaryPassword="Temp-pass-1!",
                              UserAttributes=[{"Name": "email", "Value": f"{name}@example.org"}])
        idp.admin_add_user_to_group(UserPoolId=POOL, Username=name, GroupName=group)
    yield
