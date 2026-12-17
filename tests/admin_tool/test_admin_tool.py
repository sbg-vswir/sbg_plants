"""
Admin user management (Cognito). Admins and superadmins can manage users;
nobody else can. Fake Cognito via moto.

Known gaps (xfail, strict): nothing stops an admin from granting superadmin —
to anyone, themselves included — or from deleting or demoting a superadmin.
Superadmins can promote and reject ingestion batches. Which of these to block
is a policy decision; when fixed, these tests start passing and the xfail
marker must be removed.
"""
import json

import pytest

from conftest import POOL, idp, main

ADMIN = "[admins]"
SUPER = "[superadmins]"


def call(method, path="/admin/users", body=None, params=None, groups=ADMIN):
    event = {"rawPath": path, "requestContext": {"http": {"method": method}}}
    if groups is not None:
        event["requestContext"]["authorizer"] = {"jwt": {"claims": {"cognito:groups": groups}}}
    if body is not None:
        event["body"] = json.dumps(body)
    if params:
        event["pathParameters"] = params
    resp = main.handler(event, None)
    return resp["statusCode"], json.loads(resp["body"])


def groups_of(user):
    return sorted(g["GroupName"] for g in idp.admin_list_groups_for_user(UserPoolId=POOL, Username=user)["Groups"])


def exists(user):
    return any(u["Username"] == user for u in idp.list_users(UserPoolId=POOL)["Users"])


def status_of(user):
    return idp.admin_get_user(UserPoolId=POOL, Username=user)["UserStatus"]


# --- who may use it -------------------------------------------------------------------------

@pytest.mark.parametrize("groups", ["[users]", "", "[adminsX]"])
def test_non_admins_refused(groups):
    assert call("GET", groups=groups)[0] == 403


def test_no_login_refused():
    assert call("GET", groups=None)[0] == 403


@pytest.mark.parametrize("groups", [ADMIN, SUPER, "[users admins]"])
def test_admins_can_list(groups):
    status, users = call("GET", groups=groups)
    assert status == 200
    by = {u["username"]: u for u in users}
    assert set(by) == {"alice", "adam", "sam"}
    assert by["adam"]["groups"] == ["admins"] and by["alice"]["email"] == "alice@example.org"


# --- what admins can do -------------------------------------------------------------------------

def test_create_user_with_group():
    status, _ = call("POST", body={"username": "bob", "email": "bob@example.org",
                                   "temporaryPassword": "Temp-pass-1!", "groups": ["users"]})
    assert status == 201 and groups_of("bob") == ["users"]
    assert status_of("bob") == "FORCE_CHANGE_PASSWORD"


@pytest.mark.parametrize("missing", ["username", "email", "temporaryPassword"])
def test_create_user_requires_fields(missing):
    body = {"username": "bob", "email": "bob@example.org", "temporaryPassword": "Temp-pass-1!"}
    body.pop(missing)
    assert call("POST", body=body)[0] == 400 and not exists("bob")


def test_add_and_remove_group():
    assert call("POST", "/admin/users/alice", {"group": "admins"}, {"username": "alice"})[0] == 200
    assert groups_of("alice") == ["admins", "users"]
    assert call("DELETE", "/admin/users/alice/groups/admins", params={"username": "alice", "group": "admins"})[0] == 200
    assert groups_of("alice") == ["users"]


def test_add_group_requires_group():
    assert call("POST", "/admin/users/alice", {}, {"username": "alice"})[0] == 400


def test_delete_user():
    assert call("DELETE", "/admin/users/alice", params={"username": "alice"})[0] == 200
    assert not exists("alice")


# --- password resets: admins may reset users only -------------------------------------------------

def test_admin_resets_a_user():
    status, body = call("POST", "/admin/users/alice/password", {"temporaryPassword": "New-pass-2!"}, {"username": "alice"})
    assert status == 200 and body["status"] == "FORCE_CHANGE_PASSWORD"


@pytest.mark.parametrize("target", ["adam", "sam"])
def test_admin_cannot_reset_an_admin_or_superadmin(target):
    status, _ = call("POST", f"/admin/users/{target}/password", {"temporaryPassword": "New-pass-2!"}, {"username": target})
    assert status == 403


@pytest.mark.parametrize("target", ["adam", "sam", "alice"])
def test_superadmin_can_reset_anyone(target):
    assert call("POST", f"/admin/users/{target}/password", {"temporaryPassword": "New-pass-2!"},
                {"username": target}, groups=SUPER)[0] == 200


def test_reset_requires_password():
    assert call("POST", "/admin/users/alice/password", {}, {"username": "alice"})[0] == 400


@pytest.mark.parametrize("groups", [ADMIN, SUPER])
def test_reset_unknown_user(groups):
    status, body = call("POST", "/admin/users/ghost/password", {"temporaryPassword": "New-pass-2!"},
                        {"username": "ghost"}, groups=groups)
    assert status == 400 and "not found" in body["message"]


def test_reset_rejects_weak_password(monkeypatch):
    from app import main as m

    def weak(**kw):
        raise m.cognito.exceptions.InvalidPasswordException(
            {"Error": {"Code": "InvalidPasswordException", "Message": "Password not long enough"}}, "AdminSetUserPassword")
    monkeypatch.setattr(m.cognito, "admin_set_user_password", weak)
    status, body = call("POST", "/admin/users/alice/password", {"temporaryPassword": "x"}, {"username": "alice"})
    assert status == 400 and body["message"] == "Password not long enough"


# --- routing / errors ---------------------------------------------------------------------------------

def test_unknown_route():
    assert call("PUT")[0] == 404


def test_cognito_error_is_500(monkeypatch):
    from app import main as m

    def boom(**kw):
        raise RuntimeError("cognito down")
    monkeypatch.setattr(m.cognito, "list_users", boom)
    assert call("GET")[0] == 500


# --- known gaps: privilege escalation by admins (policy decision pending) -----------------------------

GAP = pytest.mark.xfail(strict=True, reason="known gap: admins can grant or remove superadmin; awaiting a policy decision")


@GAP
def test_admin_cannot_make_themselves_superadmin():
    call("POST", "/admin/users/adam", {"group": "superadmins"}, {"username": "adam"})
    assert groups_of("adam") == ["admins"]


@GAP
def test_admin_cannot_create_a_superadmin():
    call("POST", body={"username": "eve", "email": "eve@example.org", "temporaryPassword": "Temp-pass-1!",
                       "groups": ["superadmins"]})
    assert not exists("eve") or "superadmins" not in groups_of("eve")


@GAP
def test_admin_cannot_delete_a_superadmin():
    call("DELETE", "/admin/users/sam", params={"username": "sam"})
    assert exists("sam")


@GAP
def test_admin_cannot_demote_a_superadmin():
    call("DELETE", "/admin/users/sam/groups/superadmins", params={"username": "sam", "group": "superadmins"})
    assert groups_of("sam") == ["superadmins"]
